import { useState, type CSSProperties } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useQuery } from '@tanstack/react-query'
import { Link, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { Seo, type TenantSiteData } from '../../lib/site'
import { VehiclePhoto } from '../../ui/art'
import { inkOn, money, words } from '../../ui/format'
import { Alert, Badge, Empty, Field, Select, TextArea } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { PageBand } from './TenantSite'
import { PhoneController } from '../../ui/PhoneField'

export interface PublicService { id: string; name: string; description: string; price: string | null; price_unit: string; terms: string; image_url: string; is_available: boolean }
interface CatalogueVehicle { id: string; name: string; category: string; seats: number; transmission: string; fuel_type: string; daily_rate: string; weekly_rate: string | null; security_deposit: string; images: { url: string }[] }

const UNIT: Record<string, string> = { fixed: '', per_trip: 'per trip', per_day: 'per day', per_hour: 'per hour' }
const EVENTS: [string, string][] = [['wedding', 'Wedding'], ['conference', 'Conference'], ['corporate', 'Corporate event'], ['tour', 'Tour'], ['school', 'School trip'], ['airport', 'Airport transfer'], ['private', 'Private event'], ['other', 'Other']]

const schema = z.object({
  name: z.string().min(2, 'Enter your full name'), email: z.string().email('Enter a valid email'), phone: z.string().min(7, 'Enter your phone number'),
  event_type: z.string().min(1, 'Choose a type'), event_date: z.string().min(1, 'Choose a date'), event_location: z.string().optional(),
  pickup_location: z.string().optional(), destination: z.string().optional(), passengers: z.string().optional(), duration: z.string().optional(), requirements: z.string().optional(),
})
type Values = z.infer<typeof schema>

/** Enquiry form used by the company website and the QR catalogue. It never books or charges anything. */
function EnquiryForm({ path, extra, booking }: { path: string; extra?: Record<string, string>; booking?: boolean }) {
  const [reference, setReference] = useState('')
  const [err, setErr] = useState('')
  const f = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { event_type: booking ? 'booking' : '' } })
  const e = f.formState.errors
  const onSubmit = f.handleSubmit(async (v) => {
    setErr('')
    try {
      const r = await api<{ reference: string }>(path, { method: 'POST', json: { ...v, ...extra, passengers: v.passengers ? Number(v.passengers) : null } })
      setReference(r.reference)
    } catch (x) {
      setErr(errorText(x))
    }
  })
  if (reference) return <Alert tone="success" title="Request sent">Thank you. Your request <b>{reference}</b> was sent. Staff will contact you. Nothing is booked or charged yet.</Alert>
  const field = (label: string, name: keyof Values, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Field label={label} error={e[name]?.message} {...props} {...f.register(name)} />
  )
  return (
    <form noValidate onSubmit={onSubmit} className="grid gap-4 sm:grid-cols-2">
      {field('Your name *', 'name', { autoComplete: 'name' })}
      {field('Email *', 'email', { type: 'email', autoComplete: 'email' })}
      <PhoneController control={f.control} name="phone" label="Phone" required />
      {!booking && <Select label="Occasion *" error={e.event_type?.message} {...f.register('event_type')}><option value="">Select</option>{EVENTS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}
      {field(booking ? 'Date you need it *' : 'Event date *', 'event_date', { type: 'date' })}
      {field('How long', 'duration', { placeholder: 'e.g. 3 days' })}
      {!booking && field('Event location', 'event_location', { placeholder: 'Where is the event?' })}
      {field('Pickup location', 'pickup_location', { placeholder: 'Where should we start?' })}
      {!booking && field('Destination', 'destination')}
      {field('Passengers', 'passengers', { type: 'number', min: 1 })}
      <TextArea className="sm:col-span-2" label="Anything else" placeholder="Tell us what you need" {...f.register('requirements')} />
      {err && <div className="sm:col-span-2"><Alert tone="error">{err}</Alert></div>}
      <button disabled={f.formState.isSubmitting} className="btn-primary btn-lg sm:col-span-2">{f.formState.isSubmitting ? 'Sending…' : 'Send request'}</button>
    </form>
  )
}

export function TenantServices() {
  const { t } = useOutletContext<{ t: TenantSiteData }>()
  const q = useQuery({ queryKey: ['public-services', t.slug], queryFn: () => api<PublicService[]>(`/public/tenants/${t.slug}/services/`) })
  return (
    <>
      <Seo title={`Services | ${t.name}`} description={`Chauffeur, transfer and event services from ${t.name}.`} path={`/rentals/${t.slug}/services`} />
      <PageBand eyebrow="Services" title="More than a rental" intro="Chauffeur, transfer and event services." />
      <section className="wrap py-10">
        {q.isLoading && <Loader variant="block" />}
        {q.data?.length === 0 && <Empty title="No additional services are listed yet" />}
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {q.data?.map((s) => (
            <article key={s.id} className="card group flex flex-col overflow-hidden">
              {s.image_url && <VehiclePhoto src={s.image_url} alt={s.name} className="aspect-[16/10]" />}
              <div className="flex flex-1 flex-col p-5">
                <h2 className="text-lg font-semibold text-strong">{s.name}</h2>
                <p className="accent-text mt-1 text-sm font-semibold">{s.price ? `${money(s.price)} ${UNIT[s.price_unit] ?? ''}` : 'Price on request'}</p>
                {!s.is_available && <p className="mt-2"><Badge tone="amber">Currently unavailable</Badge></p>}
                <p className="mt-3 flex-1 whitespace-pre-line text-sm text-soft">{s.description}</p>
                {s.terms && <p className="mt-3 text-xs text-muted">{s.terms}</p>}
                <Link to={`/rentals/${t.slug}/events?service=${s.id}`} className="btn-secondary mt-4">Request this service</Link>
              </div>
            </article>
          ))}
        </div>
      </section>
    </>
  )
}

export function TenantEvents() {
  const { t } = useOutletContext<{ t: TenantSiteData }>()
  const [params] = useSearchParams()
  const service = params.get('service')
  return (
    <>
      <Seo title={`Event and corporate rentals | ${t.name}`} description={`Request vehicles for weddings, conferences, tours and transfers from ${t.name}.`} path={`/rentals/${t.slug}/events`} />
      <PageBand eyebrow="Events and corporate" title="Request a rental for your event" intro="Weddings, conferences, tours, school trips, airport transfers and more." />
      <section className="mx-auto max-w-3xl px-4 py-10"><div className="card p-5 sm:p-8"><EnquiryForm path={`/public/tenants/${t.slug}/enquiries/`} extra={service ? { service } : undefined} /></div></section>
    </>
  )
}

/** Mobile catalogue opened by scanning a company's QR code. */
export function CataloguePage() {
  const { token } = useParams()
  const [picked, setPicked] = useState<CatalogueVehicle | null>(null)
  const [category, setCategory] = useState('')
  const q = useQuery({ queryKey: ['catalogue', token], retry: false, queryFn: () => api<{ company: { name: string; primary_color: string; phone: string }; branch: string | null; currency: string; vehicles: CatalogueVehicle[] }>(`/public/catalogue/${token}/`) })
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Empty title="This catalogue is no longer available" />
  const { company, branch, currency, vehicles } = q.data
  const categories = [...new Set(vehicles.map((v) => v.category))]
  const style = { '--accent': company.primary_color, '--accent-ink': inkOn(company.primary_color) } as CSSProperties
  return (
    <main style={style} className="mx-auto min-h-screen max-w-lg bg-mist pb-10">
      <Seo title={`Vehicles | ${company.name}`} noindex />
      <header className="night px-4 py-6 text-white">
        <h1 className="display text-2xl">{company.name}</h1>
        <p className="text-sm text-slate-300">{branch ?? 'All branches'}{company.phone && <> · <a href={`tel:${company.phone}`} className="">{company.phone}</a></>}</p>
        <div className="lane mt-4" />
      </header>
      {picked ? (
        <section className="p-4">
          <button type="button" onClick={() => setPicked(null)} className="btn-ghost btn-sm mb-3"><ArrowLeft size={15} />Back to vehicles</button>
          <div className="card p-4">
            <h2 className="mb-4 font-semibold">Enquire about {picked.name}</h2>
            <EnquiryForm path={`/public/catalogue/${token}/enquiries/`} extra={{ vehicle: picked.id }} booking />
          </div>
        </section>
      ) : (
        <section className="space-y-4 p-4">
          <Select label="Category" value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All categories</option>{categories.map((c) => <option key={c}>{c}</option>)}</Select>
          {vehicles.filter((v) => !category || v.category === category).map((v) => (
            <article key={v.id} className="card overflow-hidden">
              <VehiclePhoto src={v.images[0]?.url} alt={v.name} className="aspect-[16/9]" />
              <div className="p-4 text-sm">
                <h2 className="text-base font-semibold text-strong">{v.name}</h2>
                <p className="text-muted">{v.category} · {v.seats} seats · {words(v.transmission)} · {words(v.fuel_type)}</p>
                <p className="mt-2"><span className="display tabular text-xl text-strong">{money(v.daily_rate, currency)}</span> / day{v.weekly_rate && ` · ${money(v.weekly_rate)} / week`}</p>
                <p className="text-xs text-muted">Deposit {money(v.security_deposit, currency)}</p>
                <button type="button" onClick={() => { setPicked(v); window.scrollTo({ top: 0 }) }} className="btn-primary mt-3 w-full">Enquire</button>
              </div>
            </article>
          ))}
          {vehicles.length === 0 && <Empty title="No vehicles are available right now">Please ask our staff.</Empty>}
        </section>
      )}
    </main>
  )
}
