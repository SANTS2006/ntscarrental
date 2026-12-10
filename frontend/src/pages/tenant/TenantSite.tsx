import { useState, type CSSProperties, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Mail, MapPin, Menu, MessageCircle, Phone, Search, UserCog, X } from 'lucide-react'
import { Seo, useCompanyBrand, useTenantSite, type TenantSiteData } from '../../lib/site'
import { api, ApiError, setTenantSlug } from '../../lib/api'
import { UnavailablePage } from '../../ui/Unavailable'
import { useAuth } from '../../lib/auth'
import { NotificationBell } from '../../lib/NotificationBell'
import { ThemeToggle } from '../../ui/ThemeToggle'
import { UserMenu } from '../../ui/UserMenu'
import { Car3D } from '../../ui/Car3D'
import { ContactForm } from '../../ui/ContactForm'
import { FeedbackForm } from '../../ui/FeedbackForm'
import { InstallApp } from '../../ui/InstallApp'
import { NavSearch } from '../../ui/NavSearch'
import { WhatsAppButton, waDigits, whatsappUrl } from '../../ui/WhatsApp'
import { Reveal } from '../../ui/Reveal'
import { inkOn, systemPath } from '../../ui/format'
import { SystemButton } from '../../ui/SystemButton'
import { Empty, Field } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Faqs } from '../central/CentralSite'
import { VehicleCard, type PublicVehicle } from './VehicleCard'
import { CustomerReviews } from './Reviews'

type Ctx = { t: TenantSiteData }
const useT = () => useOutletContext<Ctx>().t

export const POLICIES: readonly (readonly [string, string])[] = [
  ['rental', 'Rental Policy'], ['cancellation', 'Cancellation and Refund Policy'], ['insurance', 'Insurance and Damage Policy'],
  ['payment', 'Payment Policy'], ['terms', 'Terms and Conditions'], ['privacy', 'Privacy Policy'],
]

export function TenantLayout() {
  const { slug } = useParams()
  setTenantSlug(slug ?? null)
  const q = useTenantSite(slug)
  const { user } = useAuth()
  const { pathname } = useLocation()
  const [openAt, setOpenAt] = useState<string | null>(null)
  const open = openAt === pathname
  useCompanyBrand(slug)
  if (q.isLoading) return <div className="wrap py-16"><Loader variant="page" /></div>
  if (q.error instanceof ApiError && (q.error.code === 'tenant_suspended' || q.error.code === 'tenant_deleted')) {
    return <UnavailablePage kind={q.error.code === 'tenant_deleted' ? 'deleted' : 'suspended'} />
  }
  if (q.isError || !q.data) {
    return <main className="grid min-h-screen place-items-center"><Seo title="Company not found" noindex /><Empty title="This company website is not available." action={<Link to="/" className="btn-primary">Go to the platform</Link>} /></main>
  }
  const t = q.data
  const base = `/rentals/${t.slug}`
  const style = { '--accent': t.primary_color, '--accent-ink': inkOn(t.primary_color), '--brand2': t.secondary_color } as CSSProperties
  const links: [string, string][] = [['', 'Home'], ['/vehicles', 'Vehicles'], ['/services', 'Services'], ['/events', 'Events'], ['/about', 'About'], ['/faq', 'FAQ'], ['/feedback', 'Feedback'], ['/contact', 'Contact']]
  const link = ({ isActive }: { isActive: boolean }) =>
    `border-b-2 py-1 text-sm font-medium transition ${isActive ? 'border-[var(--accent)] text-strong' : 'border-transparent text-muted hover:text-strong'}`
  const customer = user?.role === 'customer'
  const home = user ? systemPath(user) : ''
  const account = user
    ? <>
        <SystemButton />
        <span className="hidden sm:block">
          <NotificationBell allPath={customer ? `${home}/notifications` : user.role === 'platform_admin' ? undefined : '/company/notifications'} />
        </span>
        <UserMenu wide links={[{ to: customer ? `${home}/settings` : `${home}/account`, label: 'Account', icon: <UserCog size={16} /> }]} />
      </>
    : <>
        <Link to={`${base}/login`} className="btn-secondary btn-sm">Sign in</Link>
        <Link to={`${base}/register`} className="btn-primary btn-sm hidden sm:inline-flex">Register</Link>
      </>
  return (
    <div style={style} className="flex min-h-screen flex-col bg-surface">
      <header className="sticky top-0 z-20 border-b border-line bg-surface/92 backdrop-blur">
        <div style={{ background: 'var(--brand2)' }} className="h-1" />
        <div className="wrap flex h-16 items-center justify-between gap-4">
          <Link to={base} className="flex min-w-0 items-center gap-3">
            {t.logo
              ? <img src={t.logo} alt="" className="size-9 shrink-0 rounded-xl bg-white object-contain p-0.5" />
              : <span className="display grid size-9 shrink-0 place-items-center rounded-xl text-sm" style={{ background: 'var(--accent)', color: 'var(--accent-ink)' }}>{t.name.slice(0, 1).toUpperCase()}</span>}
            <span className="display truncate text-lg text-strong">{t.name}</span>
          </Link>
          <nav aria-label="Main" className="hidden gap-6 lg:flex">{links.map(([to, label]) => <NavLink key={label} end={!to} to={base + to} className={link}>{label}</NavLink>)}</nav>
          <div className="flex shrink-0 items-center gap-0.5 sm:gap-1.5">
            <NavSearch pages={[...links.map(([to, label]) => ({ label, to: base + to, group: 'Website' })), ...POLICIES.map(([k, title]) => ({ label: title, to: `${base}/policies/${k}`, group: 'Policies' })), ...(user ? [] : [{ label: 'Sign in', to: `${base}/login`, group: 'Account' }, { label: 'Register', to: `${base}/register`, group: 'Account' }])]} />
            <ThemeToggle />
            {account}
            <button type="button" onClick={() => setOpenAt(open ? null : pathname)} aria-expanded={open} aria-label="Menu" className="btn-ghost btn-sm !px-2 lg:hidden">{open ? <X size={20} /> : <Menu size={20} />}</button>
          </div>
        </div>
        {open && (
          <nav aria-label="Mobile" className="wrap flex flex-col border-t border-line py-2 lg:hidden">
            {links.map(([to, label]) => <NavLink key={label} end={!to} to={base + to} className={({ isActive }) => `rounded-lg px-3 py-2.5 text-sm font-semibold ${isActive ? 'bg-mist text-strong' : 'text-soft'}`}>{label}</NavLink>)}
            {!user && (
              <div className="mt-2 grid grid-cols-2 gap-2 border-t border-line pt-3">
                <Link to={`${base}/login`} className="btn-secondary">Sign in</Link>
                <Link to={`${base}/register`} className="btn-primary">Register</Link>
              </div>
            )}
          </nav>
        )}
      </header>
      <main className="flex-1"><Outlet context={{ t } satisfies Ctx} /></main>
      <footer className="no-print bg-ink-950 text-slate-400">
        <div className="h-1" style={{ background: 'var(--accent)' }} />
        <div className="wrap grid gap-8 py-12 text-sm sm:grid-cols-3">
          <div>
            <p className="display text-lg text-white">{t.name}</p>
            {t.site.tagline && <p className="mt-2 max-w-xs">{t.site.tagline}</p>}
          </div>
          <div>
            <p className="eyebrow mb-3 !text-slate-500">Visit</p>
            <ul className="space-y-2">{links.map(([to, label]) => <li key={label}><Link className="hover:text-white" to={base + to}>{label}</Link></li>)}</ul>
          </div>
          <div>
            <p className="eyebrow mb-3 !text-slate-500">Policies</p>
            <ul className="space-y-2">{POLICIES.map(([k, title]) => <li key={k}><Link className="hover:text-white" to={`${base}/policies/${k}`}>{title}</Link></li>)}</ul>
          </div>
        </div>
        <div className="wrap flex flex-wrap items-center justify-between gap-3 border-t border-white/10 py-5 text-xs"><p>© {new Date().getFullYear()} {t.name}</p><InstallApp className="btn-secondary btn-sm !text-xs" /></div>
      </footer>
      <WhatsAppButton number={t.site.whatsapp_number} text={`Hello ${t.name}, I would like to ask about renting a car.`} />
    </div>
  )
}

export function PageBand({ eyebrow, title, intro }: { eyebrow?: string; title: string; intro?: string }) {
  return (
    <div className="night text-white">
      <div className="wrap rise py-12 sm:py-16">
        {eyebrow && <p className="eyebrow !text-slate-300">{eyebrow}</p>}
        <h1 className="display mt-2 text-3xl sm:text-4xl">{title}</h1>
        {intro && <p className="mt-3 max-w-2xl text-slate-300">{intro}</p>}
      </div>
    </div>
  )
}

const Wrap = ({ children }: { children: ReactNode }) => <section className="wrap py-12">{children}</section>

function QuickSearch({ base }: { base: string }) {
  const navigate = useNavigate()
  const [pickup, setPickup] = useState('')
  const [back, setBack] = useState('')
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        const q = new URLSearchParams()
        if (pickup) q.set('pickup', pickup)
        if (back) q.set('return', back)
        navigate(`${base}/vehicles?${q}`)
      }}
      className="card grid items-end gap-3 p-4 text-body !shadow-lift sm:grid-cols-[1fr_1fr_auto] sm:p-5"
    >
      <Field label="Pickup" type="datetime-local" value={pickup} onChange={(e) => setPickup(e.target.value)} required={!!back} />
      <Field label="Return" type="datetime-local" value={back} min={pickup || undefined} onChange={(e) => setBack(e.target.value)} required={!!pickup} />
      <button className="btn-primary btn-lg !py-2.5"><Search size={17} />Find a car</button>
    </form>
  )
}

const PERKS: [string, string][] = [
  ['Clear, honest pricing', 'See the full price, including extras and taxes, before you book. No surprises at the counter.'],
  ['Book in minutes', 'Pick your dates, choose a vehicle and reserve online, any time of day.'],
  ['Pay your way', 'Pay online or at our counter. You get a receipt every time.'],
  ['Convenient pickup', 'Collect and return at any of our locations, with a checked and cleaned vehicle.'],
]
const BOOKING_STEPS: [string, string][] = [['Choose', 'Search by dates and pick the vehicle that suits you.'], ['Reserve', 'Confirm your details and pay online or at the counter.'], ['Collect', 'Show your licence, sign the agreement and drive away.'], ['Return', 'Bring it back on time and we refund your deposit.']]

function WhyUs({ name }: { name: string }) {
  return (
    <>
      <Wrap>
        <Reveal><p className="eyebrow">Why {name}</p><h2 className="display mt-1 text-3xl text-strong">Renting made simple</h2><div className="lane mt-4" /></Reveal>
        <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PERKS.map(([t, x], i) => <li key={t}><Reveal delay={i * 80} className="h-full"><div className="card tilt h-full p-5"><h3 className="font-semibold text-strong">{t}</h3><p className="mt-1.5 text-sm text-muted">{x}</p></div></Reveal></li>)}
        </ul>
      </Wrap>
      <div className="bg-mist"><Wrap>
        <Reveal><p className="eyebrow">How booking works</p><h2 className="display mt-1 text-3xl text-strong">Four easy steps</h2></Reveal>
        <ol className="mt-8 grid gap-x-6 gap-y-8 md:grid-cols-4">
          {BOOKING_STEPS.map(([t, x], i) => <li key={t}><Reveal delay={i * 100} className="border-t-2 border-strong pt-5"><p className="accent-text display tabular text-sm">0{i + 1}</p><h3 className="mt-2 text-lg font-semibold text-strong">{t}</h3><p className="mt-1.5 text-sm text-muted">{x}</p></Reveal></li>)}
        </ol>
      </Wrap></div>
    </>
  )
}

export function TenantHome() {
  const t = useT()
  const s = t.site
  const base = `/rentals/${t.slug}`
  const fleet = useQuery({ queryKey: ['public-featured', t.slug], queryFn: () => api<{ results: PublicVehicle[]; count: number }>(`/public/tenants/${t.slug}/vehicles/`), retry: false })
  const categories = useQuery({ queryKey: ['public-categories', t.slug], queryFn: () => api<{ id: string; name: string }[]>(`/public/tenants/${t.slug}/categories/`) })
  const branches = useQuery({ queryKey: ['pub-branches', t.slug], queryFn: () => api<{ id: string; name: string; city: string }[]>(`/public/tenants/${t.slug}/branches/`) })
  return (
    <>
      <Seo title={s.seo_title || `${t.name} | Car rental`} description={s.seo_description || s.hero_subtitle || undefined} path={base} />
      <section className="night overflow-hidden text-white">
        <div className="wrap grid items-center gap-8 pb-28 pt-14 lg:grid-cols-2 lg:pt-20">
          <div className="rise">
            <p className="eyebrow !text-slate-300">{t.name}</p>
            <h1 className="display gradient-text mt-3 text-4xl leading-[1.05] sm:text-6xl">{s.hero_title || `Rent a car with ${t.name}`}</h1>
            {(s.hero_subtitle || s.tagline) && <p className="mt-5 max-w-xl text-lg text-slate-300">{s.hero_subtitle || s.tagline}</p>}
          </div>
          <div className="rise min-w-0" style={{ animationDelay: '0.12s' }}>
            <Car3D />
            <div className="road" />
          </div>
        </div>
      </section>
      <div className="wrap relative -mt-16"><QuickSearch base={base} /></div>

      {!!categories.data?.length && (
        <Wrap><Reveal>
          <p className="eyebrow">Browse by category</p>
          <ul className="mt-4 flex flex-wrap gap-2.5">
            {categories.data.map((c) => <li key={c.id}><Link to={`${base}/vehicles?category=${c.id}`} className="btn-secondary">{c.name}<ArrowRight size={14} /></Link></li>)}
          </ul>
        </Reveal></Wrap>
      )}

      {!!fleet.data?.results.length && (
        <section className="wrap pb-14">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
            <div><p className="eyebrow">Our fleet</p><h2 className="display mt-1 text-3xl text-strong">Ready to drive</h2><div className="lane mt-4" /></div>
            <Link to={`${base}/vehicles`} className="link text-sm">See all {fleet.data.count} vehicles</Link>
          </div>
          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">{fleet.data.results.slice(0, 6).map((v, i) => <Reveal key={v.id} delay={(i % 3) * 90} className="grid"><VehicleCard slug={t.slug} v={v} /></Reveal>)}</div>
        </section>
      )}

      <WhyUs name={t.name} />

      {s.about_text && (
        <div>
          <Wrap><Reveal>
            <h2 className="display text-3xl text-strong">About {t.name}</h2>
            <p className="mt-4 line-clamp-6 max-w-3xl whitespace-pre-line text-soft">{s.about_text}</p>
            <Link to={`${base}/about`} className="link mt-4 inline-block text-sm">Read more</Link>
          </Reveal></Wrap>
        </div>
      )}

      <CustomerReviews slug={t.slug} company={t.name} />

      {!!branches.data?.length && (
        <Wrap>
          <p className="eyebrow">Pickup locations</p>
          <ul className="stagger mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {branches.data.map((b) => <li key={b.id} className="card tilt flex items-center gap-3 p-4"><MapPin size={20} className="accent-text" /><span><span className="block font-semibold text-strong">{b.name}</span><span className="text-sm text-muted">{b.city}</span></span></li>)}
          </ul>
        </Wrap>
      )}
    </>
  )
}

export function TenantAbout() {
  const t = useT()
  return (
    <>
      <Seo title={`About | ${t.name}`} description={t.site.seo_description || undefined} path={`/rentals/${t.slug}/about`} />
      <PageBand eyebrow="About us" title={`About ${t.name}`} />
      <Wrap><p className="max-w-3xl whitespace-pre-line text-soft">{t.site.about_text || 'This company has not published an about page yet.'}</p></Wrap>
    </>
  )
}

export function TenantFaq() {
  const t = useT()
  return (
    <>
      <Seo title={`FAQ | ${t.name}`} path={`/rentals/${t.slug}/faq`} />
      <PageBand eyebrow="Help" title="Frequently asked questions" />
      <Wrap>{t.site.faqs.length === 0 ? <Empty title="No questions have been published yet" /> : <Faqs items={t.site.faqs} />}</Wrap>
    </>
  )
}

export function ContactCards({ t }: { t: TenantSiteData }) {
  const wa = waDigits(t.site.whatsapp_number)
  const cards = [
    t.contact_phone && { icon: Phone, label: 'Phone', value: t.contact_phone, href: `tel:${t.contact_phone}` },
    t.contact_email && { icon: Mail, label: 'Email', value: t.contact_email, href: `mailto:${t.contact_email}` },
    wa && { icon: MessageCircle, label: 'WhatsApp', value: t.site.whatsapp_number, href: whatsappUrl(t.site.whatsapp_number, `Hello ${t.name}, I would like to ask about renting a car.`) },
    t.address && { icon: MapPin, label: 'Address', value: t.address, href: '' },
  ].filter(Boolean) as { icon: typeof Phone; label: string; value: string; href: string }[]
  if (!cards.length) return <Empty title="Contact details have not been published yet" />
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map(({ icon: Icon, label, value, href }) => {
        const body = <><Icon size={22} className="accent-text" /><p className="eyebrow mt-4">{label}</p><p className="mt-1 break-words font-semibold text-strong">{value}</p></>
        return (
          <li key={label} className="card tilt">
            {href ? <a href={href} className="block p-5" {...(href.startsWith('https') ? { target: '_blank', rel: 'noopener noreferrer' } : {})}>{body}</a> : <div className="p-5">{body}</div>}
          </li>
        )
      })}
    </ul>
  )
}

export function TenantFeedback() {
  const t = useT()
  return (
    <>
      <Seo title={`Feedback | ${t.name}`} path={`/rentals/${t.slug}/feedback`} />
      <PageBand eyebrow="Feedback" title="Tell us what you think" intro={`Let ${t.name} know how we are doing.`} />
      <Wrap><FeedbackForm key={t.slug} to={`/public/tenants/${t.slug}/feedback/`} recipient={t.name} privacyPath={`/rentals/${t.slug}/policies/privacy`} /></Wrap>
    </>
  )
}

export function TenantContact() {
  const t = useT()
  return (
    <>
      <Seo title={`Contact | ${t.name}`} path={`/rentals/${t.slug}/contact`} />
      <PageBand eyebrow="Contact" title="Contact us" intro={`Send ${t.name} a message or use their contact details.`} />
      <Wrap>
        <div className="space-y-10">
          {(t.contact_phone || t.contact_email || t.site.whatsapp_number || t.address) && <ContactCards t={t} />}
          <ContactForm key={t.slug} to={`/public/tenants/${t.slug}/contact/`} recipient={t.name} privacyPath={`/rentals/${t.slug}/policies/privacy`} />
        </div>
      </Wrap>
    </>
  )
}

export function TenantPolicy() {
  const t = useT()
  const { key } = useParams()
  const title = POLICIES.find(([k]) => k === key)?.[1]
  if (!title) return <Wrap><Empty title="This page does not exist" /></Wrap>
  const text = t.site.policies[key ?? '']
  return (
    <>
      <Seo title={`${title} | ${t.name}`} path={`/rentals/${t.slug}/policies/${key}`} />
      <PageBand eyebrow="Policies" title={title} />
      <Wrap>
        {text ? <p className="max-w-3xl whitespace-pre-line text-soft">{text}</p>
          : <p className="text-muted">This policy has not been published yet. Please contact {t.name}.</p>}
      </Wrap>
    </>
  )
}
