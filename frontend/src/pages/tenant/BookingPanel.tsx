import { useRef, useState } from 'react'
import { useForm } from 'react-hook-form'
import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { ShieldCheck } from 'lucide-react'
import { api, ApiError, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Alert, Field, Select } from '../../ui/kit'
import { QuoteSummary, type Quote } from './QuoteSummary'

interface Extra { id: string; name: string; price: string; charged: string; max_quantity: number }
interface Form { pickup: string; return: string; return_branch: string; accept_terms: boolean }

/** Quote and reserve. Every price shown comes from the server; the client never sends amounts. */
export function BookingPanel({ slug, vehicleId, initialPickup = '', initialReturn = '' }: { slug: string; vehicleId: string; initialPickup?: string; initialReturn?: string }) {
  const { user } = useAuth()
  const nav = useNavigate()
  const f = useForm<Form>({ defaultValues: { pickup: initialPickup, return: initialReturn } })
  const e = f.formState.errors
  const [qty, setQty] = useState<Record<string, number>>({})
  const [quote, setQuote] = useState<Quote | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const idem = useRef(crypto.randomUUID()) // one key per attempt: a double-click can never book twice
  const branches = useQuery({ queryKey: ['pub-branches', slug], queryFn: () => api<{ id: string; name: string; city: string }[]>(`/public/tenants/${slug}/branches/`) })
  const extras = useQuery({ queryKey: ['pub-extras', slug], queryFn: () => api<Extra[]>(`/public/tenants/${slug}/extras/`) })
  const staff = !!user && user.role !== 'customer'

  const payload = (v: Form) => ({
    vehicle: vehicleId, pickup: v.pickup, return: v.return,
    extras: Object.entries(qty).filter(([, n]) => n > 0).map(([extra, quantity]) => ({ extra, quantity })),
  })
  const getQuote = async () => {
    if (!(await f.trigger(['pickup', 'return']))) return
    setErr(''); setQuote(null); setBusy(true)
    try { setQuote(await api<Quote>(`/public/tenants/${slug}/quote/`, { method: 'POST', json: payload(f.getValues()) })) } catch (x) { setErr(errorText(x)) } finally { setBusy(false) }
  }
  const reserve = f.handleSubmit(async (v) => {
    if (!user) return nav(`/rentals/${slug}/login`)
    if (!quote) return
    setErr(''); setBusy(true)
    try {
      const made = await api<{ id: string }>('/reservations/', { method: 'POST', headers: { 'Idempotency-Key': idem.current }, json: { ...payload(v), return_branch: v.return_branch, accept_terms: v.accept_terms, expected_total: quote.total } })
      nav(`/rentals/${slug}/account/bookings/${made.id}`)
    } catch (x) {
      if (x instanceof ApiError && x.code === 'price_changed') { setQuote(x.details as Quote); setErr('The price changed. Please review the new total.') } else setErr(errorText(x))
      if (x instanceof ApiError) idem.current = crypto.randomUUID() // no answer: retry with the same key
    } finally { setBusy(false) }
  })
  const changed = () => setQuote(null)
  return (
    <form noValidate onSubmit={(x) => { x.preventDefault(); if (quote) reserve(); else getQuote() }} className="card space-y-4 p-5 !shadow-lift sm:p-6">
      <div>
        <p className="eyebrow">Step {quote ? '2 of 2' : '1 of 2'}</p>
        <h2 className="display mt-1 text-xl text-strong">{quote ? 'Review and reserve' : 'Check availability and price'}</h2>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Pickup" type="datetime-local" required error={e.pickup && 'Choose a pickup time'} {...f.register('pickup', { required: true, onChange: changed })} />
        <Field label="Return" type="datetime-local" required error={e.return && 'Choose a return time'} {...f.register('return', { required: true, onChange: changed })} />
      </div>
      <Select label="Return location" required error={e.return_branch && 'Choose where you will return it'} {...f.register('return_branch', { required: quote !== null })}>
        <option value="">Select a branch</option>{branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name} ({b.city})</option>)}
      </Select>
      {!!extras.data?.length && (
        <fieldset>
          <legend className="label mb-2">Extras</legend>
          <ul className="divide-y divide-line rounded-xl border border-line">
            {extras.data.map((x) => (
              <li key={x.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-sm">
                <span><span className="font-medium text-strong">{x.name}</span><span className="block text-xs text-muted">{x.price} {x.charged === 'per_day' ? 'per day' : 'per rental'}</span></span>
                <input type="number" min={0} max={x.max_quantity} placeholder="0" value={qty[x.id] ?? 0} aria-label={`${x.name} quantity`} className="input !mt-0 !w-20 !py-1.5"
                       onChange={(ev) => { setQty({ ...qty, [x.id]: Number(ev.target.value) }); changed() }} />
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      {!quote && <button className="btn-primary btn-lg w-full" disabled={busy}>{busy ? 'Checking…' : 'Check price'}</button>}
      {quote && (
        <>
          <QuoteSummary quote={quote} />
          <label className="check">
            <input type="checkbox" {...f.register('accept_terms', { required: true })} />
            <span>I accept the <Link className="link" to={`/rentals/${slug}/policies/rental`}>rental terms</Link> and <Link className="link" to={`/rentals/${slug}/policies/cancellation`}>cancellation policy</Link></span>
          </label>
          {e.accept_terms && <p className="text-xs font-medium text-red-600">Please accept the terms to continue.</p>}
          {staff
            ? <Alert tone="info">You are signed in as staff. Create bookings for customers from <Link className="link" to="/company/bookings/new">the dashboard</Link>.</Alert>
            : <button className="btn-primary btn-lg w-full" disabled={busy}>{user ? (busy ? 'Reserving…' : 'Reserve now') : 'Sign in to reserve'}</button>}
          <p className="flex gap-2 text-xs text-muted"><ShieldCheck size={15} className="shrink-0" />The vehicle is held for a limited time while you pay. Your booking is confirmed once payment is verified.</p>
        </>
      )}
      {err && <Alert tone="error">{err}</Alert>}
    </form>
  )
}
