import { money } from '../../ui/format'

export interface Quote { currency: string; days: number; base_amount: string; adjustments_amount: string; extras_amount: string; tax_amount: string; total: string; security_deposit: string; lines: { label: string; amount: string }[] }

/** A server-calculated price, shown as the server sent it. */
export function QuoteSummary({ quote }: { quote: Quote }) {
  return (
    <div className="rounded-xl bg-mist p-4 text-sm">
      <ul className="space-y-1.5">{quote.lines.map((l, i) => <li key={i} className="flex justify-between gap-3"><span className="text-soft">{l.label}</span><span className="tabular">{money(l.amount)}</span></li>)}</ul>
      {Number(quote.tax_amount) > 0 && <p className="mt-1.5 flex justify-between"><span className="text-soft">Tax</span><span className="tabular">{money(quote.tax_amount)}</span></p>}
      <p className="mt-3 flex items-baseline justify-between border-t border-line pt-3"><span className="font-semibold">Total</span><span className="display tabular text-2xl text-strong">{money(quote.total, quote.currency)}</span></p>
      <p className="mt-1 flex justify-between text-xs text-muted"><span>Refundable security deposit</span><span className="tabular">{money(quote.security_deposit, quote.currency)}</span></p>
    </div>
  )
}
