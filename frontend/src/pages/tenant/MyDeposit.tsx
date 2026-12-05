import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { money, words } from '../../ui/format'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Entry { id: string; entry_type: string; amount: string; reason: string; reversed: boolean; disputes: { status: string; resolution: string }[] }
interface Statement { currency: string; collected: string; deducted: string; refunded: string; balance: string; entries: Entry[] }

/** A customer's security-deposit statement for one reservation, with the right to dispute deductions. */
export function MyDeposit({ reservationId }: { reservationId: string }) {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const q = useQuery({ queryKey: ['my-dep', reservationId], queryFn: () => api<Statement>(`/deposits/${reservationId}/`) })
  const dispute = useMutation({
    mutationFn: ({ id, message }: { id: string; message: string }) => api(`/deposits/entries/${id}/dispute/`, { method: 'POST', json: { message } }),
    onSuccess: () => { toast('Your dispute was sent to the company.'); qc.invalidateQueries({ queryKey: ['my-dep', reservationId] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const raise = async (id: string) => {
    const v = await ask({ title: 'Dispute this deduction', fields: [{ name: 'message', label: 'Why do you disagree?', type: 'textarea', required: true }], confirmLabel: 'Send dispute' })
    if (v) dispute.mutate({ id, message: v.message })
  }
  const d = q.data
  if (q.isLoading) return <Loader variant="block" />
  if (!d) return <p className="text-sm text-muted">No deposit statement is available.</p>
  return (
    <div className="text-sm">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {([['Collected', d.collected], ['Deducted', d.deducted], ['Refunded', d.refunded], ['Balance', d.balance]] as const).map(([k, v]) => (
          <div key={k} className="rounded-xl bg-mist p-3"><dt className="eyebrow">{k}</dt><dd className="tabular mt-1 font-semibold">{money(v, d.currency)}</dd></div>
        ))}
      </dl>
      <ul className="mt-3 divide-y divide-line">
        {d.entries.map((e) => (
          <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span>{words(e.entry_type)}: <b className="tabular">{money(e.amount)}</b> · {e.reason}{e.disputes[0] && ` (dispute ${e.disputes[0].status}${e.disputes[0].resolution ? `: ${e.disputes[0].resolution}` : ''})`}</span>
            {e.entry_type === 'deduction' && !e.reversed && !e.disputes.some((x) => x.status === 'open') && <button type="button" className="link" onClick={() => raise(e.id)}>Dispute</button>}
          </li>
        ))}
      </ul>
    </div>
  )
}
