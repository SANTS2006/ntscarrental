import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Car, Heart, SlidersHorizontal } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { ShowMore, fetchAll, usePagedList } from '../../lib/paging'
import { Seo, type TenantSiteData } from '../../lib/site'
import { VehiclePhoto } from '../../ui/art'
import { money, words } from '../../ui/format'
import { Alert, Empty, Field, Select, Skeleton } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'
import { BookingPanel } from './BookingPanel'
import { VehicleCard, type PublicVehicle } from './VehicleCard'

const KEYS = ['pickup', 'return', 'category', 'transmission', 'fuel_type', 'min_seats', 'max_price'] as const
type Filters = Record<(typeof KEYS)[number], string>

const useT = () => useOutletContext<{ t: TenantSiteData }>().t

export function TenantVehicles() {
  const t = useT()
  // Filters live in the address bar, so a search can be bookmarked and survives going back.
  const [params, setParams] = useSearchParams()
  const [showFilters, setShowFilters] = useState(false)
  const filters = Object.fromEntries(KEYS.map((k) => [k, params.get(k) ?? ''])) as Filters
  const f = useForm<Filters>({ values: filters })
  const categories = useQuery({ queryKey: ['public-categories', t.slug], queryFn: () => api<{ id: string; name: string }[]>(`/public/tenants/${t.slug}/categories/`) })
  const search = new URLSearchParams() // URLSearchParams encodes '+' in time-zone offsets correctly
  KEYS.forEach((k) => filters[k] && search.set(k, filters[k]))
  const q = usePagedList<PublicVehicle>(['public-vehicles', t.slug, search.toString()], `/public/tenants/${t.slug}/vehicles/?${search}`, { retry: false })
  const apply = f.handleSubmit((v) => { setParams(Object.fromEntries(Object.entries(v).filter(([, x]) => x))); setShowFilters(false) })
  const dates = new URLSearchParams()
  if (filters.pickup) dates.set('pickup', filters.pickup)
  if (filters.return) dates.set('return', filters.return)
  const active = KEYS.filter((k) => filters[k]).length
  return (
    <>
      <Seo title={`Vehicles | ${t.name}`} description={`Browse vehicles available from ${t.name}.`} path={`/rentals/${t.slug}/vehicles`} />
      <div className="night text-white">
        <div className="wrap py-10">
          <h1 className="display text-3xl sm:text-4xl">Find your car</h1>
          <p className="mt-2 text-slate-300">Choose your dates to see only vehicles that are really free.</p>
        </div>
      </div>
      <section className="wrap grid items-start gap-6 py-8 lg:grid-cols-[18rem_1fr]">
        <button type="button" onClick={() => setShowFilters(!showFilters)} aria-expanded={showFilters} className="btn-secondary lg:hidden"><SlidersHorizontal size={16} />Search and filters{active > 0 && ` (${active})`}</button>
        <form onSubmit={apply} className={`card space-y-4 p-5 lg:sticky lg:top-24 lg:block ${showFilters ? '' : 'hidden'}`}>
          <Field label="Pickup date and time" type="datetime-local" {...f.register('pickup')} />
          <Field label="Return date and time" type="datetime-local" {...f.register('return')} />
          <Select label="Category" {...f.register('category')}><option value="">Any category</option>{categories.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
          <Select label="Transmission" {...f.register('transmission')}><option value="">Any</option><option value="automatic">Automatic</option><option value="manual">Manual</option></Select>
          <Select label="Fuel" {...f.register('fuel_type')}><option value="">Any</option>{['petrol', 'diesel', 'hybrid', 'electric', 'lpg'].map((x) => <option key={x} value={x}>{words(x)}</option>)}</Select>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Min. seats" type="number" min={1} {...f.register('min_seats')} />
            <Field label="Max. per day" type="number" min={0} {...f.register('max_price')} />
          </div>
          <button className="btn-primary w-full">Search</button>
          {active > 0 && <button type="button" onClick={() => setParams({})} className="btn-ghost w-full">Clear all</button>}
        </form>
        <div className="min-w-0">
          {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
          {q.isLoading && <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <div key={i} className="skeleton h-80" />)}</div>}
          {q.data && <p className="tabular mb-4 text-sm text-muted" role="status">{q.data.count} vehicle{q.data.count === 1 ? '' : 's'} {filters.pickup ? 'available for your dates' : 'in the fleet'}</p>}
          {q.data?.results.length === 0 && <div className="card"><Empty icon={<Car size={22} />} title="No vehicles match these criteria">Try different dates or fewer filters.</Empty></div>}
          <div className="stagger grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {q.data?.results.map((v) => <VehicleCard key={v.id} slug={t.slug} v={v} search={dates.size ? `?${dates}` : ''} />)}
          </div>
          <ShowMore q={q} />
        </div>
      </section>
    </>
  )
}

function SaveButton({ vehicleId }: { vehicleId: string }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const { user } = useAuth()
  const enabled = user?.role === 'customer'
  const saved = useQuery({ queryKey: ['me-saved'], enabled, queryFn: () => fetchAll<{ id: string; vehicle: { id: string } }>('/customers/me/saved-vehicles/') })
  const entry = saved.data?.results.find((s) => s.vehicle.id === vehicleId)
  const toggle = useMutation({
    mutationFn: () => entry ? api(`/customers/me/saved-vehicles/${entry.id}/`, { method: 'DELETE' }) : api('/customers/me/saved-vehicles/', { method: 'POST', json: { vehicle: vehicleId } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['me-saved'] }); toast(entry ? 'Removed from saved vehicles.' : 'Saved to your account.') },
    onError: (e) => toast(errorText(e), 'error'),
  })
  if (!enabled) return null
  return (
    <button type="button" onClick={() => toggle.mutate()} disabled={toggle.isPending || saved.isLoading} aria-pressed={!!entry} className="btn-secondary btn-sm">
      <Heart size={15} fill={entry ? 'currentColor' : 'none'} style={entry ? { color: 'var(--accent)' } : undefined} />{entry ? 'Saved' : 'Save'}
    </button>
  )
}

export function TenantVehicleDetail() {
  const t = useT()
  const { id } = useParams()
  const [params] = useSearchParams()
  const [shown, setShown] = useState(0)
  const q = useQuery({ queryKey: ['public-vehicle', t.slug, id], queryFn: () => api<PublicVehicle>(`/public/tenants/${t.slug}/vehicles/${id}/`), retry: false })
  if (q.isLoading) return <div className="wrap py-10"><Skeleton rows={6} /></div>
  if (!q.data) return <section className="wrap py-10"><Seo title="Vehicle not found" noindex /><Empty icon={<Car size={22} />} title="This vehicle is not available" action={<Link to={`/rentals/${t.slug}/vehicles`} className="btn-primary">Browse vehicles</Link>} /></section>
  const v = q.data
  const rates: [string, string | null][] = [
    ['Daily rate', v.daily_rate], ['Weekly rate', v.weekly_rate], ['Monthly rate', v.monthly_rate], ['Security deposit', v.security_deposit],
    ['Extra mileage charge', v.extra_mileage_charge], ['Late return charge', v.late_return_charge],
  ]
  const specs: [string, string][] = [
    ['Seats', String(v.seats)], ['Doors', String(v.doors)], ['Transmission', words(v.transmission)], ['Fuel', words(v.fuel_type)],
    ['Air conditioning', v.has_air_conditioning ? 'Yes' : 'No'], ...(v.color ? [['Colour', v.color] as [string, string]] : []),
  ]
  return (
    <>
      <Seo title={`${v.name} | ${t.name}`} description={v.description.slice(0, 160) || undefined} path={`/rentals/${t.slug}/vehicles/${v.id}`} />
      <section className="wrap py-8">
        <Link to={`/rentals/${t.slug}/vehicles`} className="mb-5 inline-flex items-center gap-2 text-sm font-medium text-muted hover:text-strong"><ArrowLeft size={15} />All vehicles</Link>
        <div className="grid items-start gap-8 lg:grid-cols-[1.35fr_1fr]">
          <div className="min-w-0 space-y-6">
            <div>
              <VehiclePhoto src={v.images[shown]?.url} alt={v.name} className="aspect-[16/10] rounded-2xl" />
              {v.images.length > 1 && (
                <div className="mt-3 flex gap-2 overflow-x-auto pb-1">
                  {v.images.map((img, i) => (
                    <button key={img.url} type="button" onClick={() => setShown(i)} aria-label={`Show ${img.kind} photo ${i + 1}`} aria-current={i === shown}
                            className={`h-16 w-24 shrink-0 overflow-hidden rounded-lg border-2 ${i === shown ? 'border-[var(--accent)]' : 'border-transparent opacity-70'}`}>
                      <img src={img.url} alt="" loading="lazy" className="size-full object-cover" />
                    </button>
                  ))}
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="eyebrow">{v.category} · {v.year}</p>
                <h1 className="display mt-1 text-3xl text-strong sm:text-4xl">{v.name}</h1>
                <p className="mt-1 text-sm text-muted">Collect from {v.branch}, {v.branch_city}</p>
              </div>
              <SaveButton vehicleId={v.id} />
            </div>
            {v.description && <p className="whitespace-pre-line text-soft">{v.description}</p>}
            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-3">
              {specs.map(([k, val]) => <div key={k} className="bg-surface p-4"><dt className="eyebrow">{k}</dt><dd className="mt-1 font-semibold text-strong">{val}</dd></div>)}
            </dl>
            <div className="card overflow-hidden">
              <h2 className="border-b border-line px-5 py-4 text-sm font-semibold">Rates and charges</h2>
              <table className="w-full text-sm"><tbody>{rates.filter(([, val]) => val).map(([k, val]) => <tr key={k} className="border-t border-line first:border-0"><th scope="row" className="px-5 py-3 text-left font-normal text-muted">{k}</th><td className="tabular px-5 py-3 text-right font-semibold">{money(val)}</td></tr>)}</tbody></table>
            </div>
          </div>
          <div className="lg:sticky lg:top-24">
            <BookingPanel slug={t.slug} vehicleId={v.id} initialPickup={params.get('pickup') ?? ''} initialReturn={params.get('return') ?? ''} />
          </div>
        </div>
      </section>
    </>
  )
}
