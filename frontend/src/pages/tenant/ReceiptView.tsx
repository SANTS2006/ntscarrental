import { useMutation, useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ArrowLeft, Mail, Printer } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Seo } from '../../lib/site'
import { dateTime, money, words } from '../../ui/format'
import { Empty } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Content {
  company: { name: string; address: string; phone: string; email: string }
  branch: string; customer: { name: string; email: string }; reservation: string
  vehicle: { name: string; registration: string }; amount: string; currency: string; rental_part: string; deposit_part: string
  method: string; verified_by_gateway: boolean; transaction_reference: string; external_reference: string
  paid_at: string; remaining_balance: string; cashier: string | null
}
interface Receipt { id: string; number: string; content: Content }

/** Printable receipt (works for customers and staff). Use the browser's Print / Save as PDF. */
export function ReceiptView() {
  const { id } = useParams()
  const { user } = useAuth()
  const { toast } = useFeedback()
  const q = useQuery({ queryKey: ['receipt', id], queryFn: () => api<Receipt>(`/receipts/${id}/`), retry: false })
  const send = useMutation({ mutationFn: () => api<{ detail: string }>(`/receipts/${id}/email/`, { method: 'POST' }), onSuccess: (r) => toast(r.detail), onError: (e) => toast(errorText(e), 'error') })
  if (q.isLoading) return <div className="mx-auto max-w-lg p-6"><Loader variant="page" /></div>
  if (!q.data) return <Empty title="Receipt not found">Sign in with the account the payment belongs to.</Empty>
  const { number, content: c } = q.data
  const canEmail = !!user && user.role !== 'customer' && user.permissions.includes('payments.record')
  const rows: [string, string | null][] = [
    ['Branch', c.branch], ['Customer', `${c.customer.name} (${c.customer.email})`], ['Reservation', c.reservation],
    ['Vehicle', `${c.vehicle.name} (${c.vehicle.registration})`], ['Method', `${words(c.method)}${c.verified_by_gateway ? ' (verified by gateway)' : ' (recorded at office)'}`],
    ['Transaction reference', c.transaction_reference], ['Office reference', c.external_reference], ['Date', dateTime(c.paid_at)],
    ['Towards rental', money(c.rental_part, c.currency)], ['Towards security deposit', money(c.deposit_part, c.currency)], ['Cashier', c.cashier],
  ]
  return (
    <main className="min-h-screen bg-mist px-4 py-8">
      <Seo title={`Receipt ${number}`} noindex />
      <div className="mx-auto max-w-lg">
        <div className="no-print mb-4 flex flex-wrap justify-between gap-2">
          <button type="button" onClick={() => window.history.back()} className="btn-ghost"><ArrowLeft size={16} />Back</button>
          <span className="flex gap-2">
            {canEmail && <button type="button" onClick={() => send.mutate()} disabled={send.isPending} className="btn-secondary"><Mail size={16} />Email to customer</button>}
            <button type="button" onClick={() => window.print()} className="btn-dark"><Printer size={16} />Print or save</button>
          </span>
        </div>
        <article className="card overflow-hidden">
          <div className="bg-ink-900 p-6 text-white print:bg-surface print:text-strong">
            <h1 className="display text-xl">{c.company.name}</h1>
            <p className="text-sm text-slate-300 print:text-soft">{[c.company.address, c.company.phone, c.company.email].filter(Boolean).join(' · ')}</p>
          </div>
          <div className="p-6">
            <p className="eyebrow">Receipt</p>
            <h2 className="display tabular text-2xl">{number}</h2>
            <table className="mt-4 w-full text-sm"><tbody>
              {rows.filter(([, v]) => v).map(([k, v]) => <tr key={k} className="border-t border-line"><th scope="row" className="py-2 pr-4 text-left font-normal text-muted">{k}</th><td className="py-2 text-right">{v}</td></tr>)}
            </tbody></table>
            <p className="mt-4 flex items-baseline justify-between border-t-2 border-strong pt-4"><span className="font-semibold">Amount paid</span><span className="display tabular text-2xl">{money(c.amount, c.currency)}</span></p>
            <p className="mt-1 flex justify-between text-sm text-soft"><span>Remaining balance</span><span className="tabular">{money(c.remaining_balance, c.currency)}</span></p>
          </div>
        </article>
      </div>
    </main>
  )
}
