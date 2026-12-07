import { useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom'
import { ArrowRight, Building2, CalendarCheck, Car, Check, CreditCard, FileSignature, Mail, Menu, MessageCircle, Phone, ShieldCheck, Users, Wrench, X } from 'lucide-react'
import { Seo, usePlatformPublic, usePublicPlans, useSecretClicks } from '../../lib/site'
import { Mark } from '../../ui/art'
import { Car3D } from '../../ui/Car3D'
import { ContactForm } from '../../ui/ContactForm'
import { FeedbackForm } from '../../ui/FeedbackForm'
import { InstallApp } from '../../ui/InstallApp'
import { NavSearch } from '../../ui/NavSearch'
import { WhatsAppButton, waDigits, whatsappUrl } from '../../ui/WhatsApp'
import { Reveal } from '../../ui/Reveal'
import { ThemeToggle } from '../../ui/ThemeToggle'
import { SystemButton } from '../../ui/SystemButton'
import { useAuth } from '../../lib/auth'
import { money } from '../../ui/format'
import site from '../../content/site.json'
import { LEGAL_TEXT } from './legalText'
import { Alert, Empty } from '../../ui/kit'
import { Loader } from '../../ui/Loader'

const nav = [
  ['/', 'Home'], ['/features', 'Features'], ['/how-it-works', 'How it works'], ['/pricing', 'Pricing'], ['/faq', 'FAQ'], ['/feedback', 'Feedback'], ['/contact', 'Contact'],
] as const

const LEGAL: readonly (readonly [string, string])[] = [
  ['privacy', 'Privacy Policy'], ['terms', 'Terms of Use'], ['payment-refund', 'Payment and Refund Policy'],
  ['cookies', 'Cookie Policy'], ['security', 'Security Information'], ['data-protection', 'Data Protection Policy'],
]

export function CentralLayout() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { data: p } = usePlatformPublic()
  const secretClick = useSecretClicks(() => navigate('/login'))
  const { user } = useAuth()
  const [openAt, setOpenAt] = useState<string | null>(null)
  const open = openAt === pathname // navigating closes the menu
  const name = p?.platform_name ?? 'NTS Car Rental System'
  const link = ({ isActive }: { isActive: boolean }) => `rounded-lg px-3 py-2 text-sm font-medium transition ${isActive ? 'bg-white/10 text-white' : 'text-slate-300 hover:text-white'}`
  return (
    <div className="flex min-h-screen flex-col bg-surface" onClick={secretClick}>
      <header className="sticky top-0 z-20 border-b border-white/10 bg-ink-950/95 text-white backdrop-blur">
        <div className="wrap flex h-16 items-center gap-3">
          <Link to="/" className="flex min-w-0 items-center gap-2.5"><Mark className="size-10" /><span className="display truncate text-base">{name}</span></Link>
          <div className="flex-1" />
          <nav aria-label="Main" className="hidden items-center gap-1 lg:flex">
            {nav.map(([to, label]) => <NavLink key={to} end={to === '/'} to={to} className={link}>{label}</NavLink>)}
          </nav>
          <NavSearch light pages={[...nav, ['/about', 'About'] as const, ...LEGAL.map(([k, t]) => [`/legal/${k}`, t] as const)].map(([to, label]) => ({ label, to, group: to.startsWith('/legal') ? 'Legal' : 'Pages' }))} />
          <ThemeToggle className="!text-slate-300 hover:!bg-white/10 hover:!text-white" />
          {user ? <SystemButton /> : <Link to="/contact" className="btn-primary btn-sm hidden sm:inline-flex">Register your company</Link>}
          <button type="button" onClick={() => setOpenAt(open ? null : pathname)} aria-expanded={open} aria-label="Menu" className="rounded-lg p-2 lg:hidden">{open ? <X size={22} /> : <Menu size={22} />}</button>
        </div>
        {open && (
          <nav aria-label="Mobile" className="wrap flex flex-col gap-1 border-t border-white/10 py-3 lg:hidden">
            {[...nav, ['/about', 'About'] as const].map(([to, label]) => <NavLink key={to} end={to === '/'} to={to} className={link}>{label}</NavLink>)}
          </nav>
        )}
      </header>
      <main className="flex-1"><Outlet /></main>
      <footer className="bg-ink-950 text-slate-400">
        <div className="road opacity-60" />
        <div className="wrap grid gap-8 py-12 text-sm sm:grid-cols-3">
          <div>
            <div className="flex items-center gap-2.5 text-white"><Mark className="size-10" /><span className="display">{name}</span></div>
            <p className="mt-3 max-w-xs">Booking websites and fleet management for car rental companies.</p>
          </div>
          <div>
            <p className="eyebrow mb-3 !text-slate-500">Product</p>
            <ul className="space-y-2">{[...nav, ['/about', 'About'] as const].map(([to, label]) => <li key={to}><Link className="hover:text-white" to={to}>{label}</Link></li>)}</ul>
          </div>
          <div>
            <p className="eyebrow mb-3 !text-slate-500">Legal</p>
            <ul className="space-y-2">{LEGAL.map(([slug, title]) => <li key={slug}><Link className="hover:text-white" to={`/legal/${slug}`}>{title}</Link></li>)}</ul>
          </div>
        </div>
        <div className="wrap flex flex-wrap items-center justify-between gap-3 border-t border-white/10 py-5 text-xs"><p>© {new Date().getFullYear()} {name}</p><InstallApp className="btn-secondary btn-sm !text-xs" /></div>
      </footer>
      <WhatsAppButton number={p?.whatsapp_number} text={`Hello ${name}, I would like to know more about your platform.`} />
    </div>
  )
}

function Band({ eyebrow, title, intro }: { eyebrow: string; title: string; intro?: string }) {
  return (
    <section className="night text-white">
      <div className="wrap rise py-16 sm:py-20">
        <p className="eyebrow !text-signal-400">{eyebrow}</p>
        <h1 className="display mt-3 max-w-3xl text-4xl sm:text-5xl">{title}</h1>
        {intro && <p className="mt-4 max-w-2xl text-lg text-slate-300">{intro}</p>}
      </div>
    </section>
  )
}

const Section = ({ children, className = '' }: { children: ReactNode; className?: string }) => <section className={`wrap py-14 sm:py-20 ${className}`}>{children}</section>

function Heading({ eyebrow, title }: { eyebrow: string; title: string }) {
  return (
    <Reveal className="mb-10 max-w-2xl">
      <p className="eyebrow">{eyebrow}</p>
      <h2 className="display mt-2 text-3xl text-strong sm:text-4xl">{title}</h2>
      <div className="lane mt-5" />
    </Reveal>
  )
}

// The words are in src/content so that the server can write them into the page too. Icons follow their order.
const FEATURE_ICONS = [Car, CalendarCheck, CreditCard, FileSignature, Building2, Users, Wrench, ShieldCheck]
const FEATURES = site.features.map((f, i) => ({ ...f, icon: FEATURE_ICONS[i] }))

const FeatureGrid = () => (
  <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
    {FEATURES.map(({ icon: Icon, title, text }, i) => (
      <li key={title}><Reveal delay={(i % 4) * 80} className="h-full"><div className="card tilt group h-full p-6">
        <span className="grid size-11 place-items-center rounded-xl bg-contrast text-on-contrast transition group-hover:bg-[var(--accent)] group-hover:text-[var(--accent-ink)]"><Icon size={20} /></span>
        <h3 className="mt-5 font-semibold text-strong">{title}</h3>
        <p className="mt-1.5 text-sm text-muted">{text}</p>
      </div></Reveal></li>
    ))}
  </ul>
)

const STEPS = site.steps as [string, string][]

const Steps = () => (
  <ol className="grid gap-x-6 gap-y-8 md:grid-cols-4">
    {STEPS.map(([title, text], i) => (
      <li key={title}><Reveal delay={i * 100} className="border-t-2 border-strong pt-5">
        <p className="accent-text display tabular text-sm">0{i + 1}</p>
        <h3 className="mt-2 text-lg font-semibold text-strong">{title}</h3>
        <p className="mt-1.5 text-sm text-muted">{text}</p>
      </Reveal></li>
    ))}
  </ol>
)

function CallToAction() {
  return (
    <Section>
      <Reveal><div className="night overflow-hidden rounded-3xl px-6 py-12 text-white sm:px-12">
        <h2 className="display max-w-xl text-3xl">Ready to put your fleet online?</h2>
        <p className="mt-3 max-w-lg text-slate-300">Tell us about your company and we will set up your website and management system.</p>
        <Link to="/contact" className="btn-primary btn-lg mt-7">Talk to us <ArrowRight size={18} /></Link>
      </div></Reveal>
    </Section>
  )
}

const FACTS: [string, string][] = [['7', 'staff roles with their own permissions'], ['16', 'reports with CSV and PDF export'], ['1', 'website per company, in its own colours'], ['0', "access to another company's data"]]

const AUDIENCES: [string, string][] = [
  ['Owners and administrators', 'See revenue, bookings and branch performance, set prices and control exactly what each person may do.'],
  ['Branch managers and agents', 'Handle reservations, handovers and returns with checklists, photos and e-signed agreements.'],
  ['Cashiers and accountants', 'Record payments, issue receipts, manage refunds and deposits, withdraw money, and keep a full audit trail.'],
  ['Customers', 'Browse the fleet, book and pay online, sign the agreement and follow their rentals from their own account.'],
]

const TRUST: [string, string][] = [
  ['Every company is separate', 'Each company sees only its own vehicles, customers and money. This is enforced on the server, not just on screen.'],
  ['Payments you can trust', 'Online payments are confirmed with the payment provider, never by a customer returning to a web page. Card details and PINs are never stored.'],
  ['Deposits kept apart', 'Security deposits are tracked in their own ledger and are never counted as ordinary income.'],
  ['A record of everything', 'Payments, refunds, withdrawals and changes are written to an audit log that cannot be edited. Encrypted backups protect your data.'],
]

function Facts() {
  return (
    <div className="border-y border-line bg-surface">
      <ul className="wrap grid grid-cols-2 gap-6 py-8 lg:grid-cols-4">
        {FACTS.map(([n, t]) => <li key={t}><p className="display tabular accent-text text-4xl">{n}</p><p className="mt-1 text-sm text-muted">{t}</p></li>)}
      </ul>
    </div>
  )
}

function Audiences() {
  return (
    <ul className="grid gap-4 sm:grid-cols-2">
      {AUDIENCES.map(([t, x], i) => (
        <li key={t}><Reveal delay={(i % 2) * 80} className="h-full"><div className="card tilt h-full p-6">
          <h3 className="font-semibold text-strong">{t}</h3><p className="mt-1.5 text-sm text-muted">{x}</p>
        </div></Reveal></li>
      ))}
    </ul>
  )
}

function Trust() {
  return (
    <div className="night text-white"><Section>
      <Heading eyebrow="Security and trust" title="Built to be careful with your money and data" />
      <ul className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {TRUST.map(([t, x]) => <li key={t} className="border-t-2 border-white/20 pt-5"><h3 className="flex items-center gap-2 font-semibold"><ShieldCheck size={18} className="text-signal-400" />{t}</h3><p className="mt-2 text-sm text-slate-300">{x}</p></li>)}
      </ul>
    </Section></div>
  )
}

export function HomePage() {
  const { data: p } = usePlatformPublic()
  return (
    <>
      <Seo title={`${p?.platform_name ?? 'NTS Car Rental System'} | Car rental booking and management software`}
           description="Run your car rental business online: fleet, bookings, payments, branches and staff in one secure platform." path="/" />
      <section className="night overflow-hidden text-white">
        <div className="wrap grid items-center gap-10 py-16 sm:py-24 lg:grid-cols-[1.1fr_1fr]">
          <div className="rise">
            <p className="eyebrow !text-signal-400">Car rental management platform</p>
            <h1 className="display gradient-text mt-4 text-4xl leading-[1.05] sm:text-6xl">Run every car, booking and branch from one place.</h1>
            <p className="mt-6 max-w-xl text-lg text-slate-300">Your own booking website and a complete operations system for vehicles, customers, payments and staff.</p>
            <div className="mt-9 flex flex-wrap gap-3">
              <Link to="/contact" className="btn-primary btn-lg">Get started <ArrowRight size={18} /></Link>
              <Link to="/how-it-works" className="btn btn-lg border border-white/20 text-white hover:bg-white/10">See how it works</Link>
            </div>
          </div>
          <div className="rise min-w-0" style={{ animationDelay: '0.12s' }}>
            <Car3D />
            <div className="road" />
            <p className="mt-3 text-center text-xs text-slate-500">Drag to turn the car</p>
            <ul className="stagger mt-5 grid grid-cols-3 gap-3 text-center text-xs text-slate-300">
              {['Book online', 'Hand over', 'Get paid'].map((t) => <li key={t} className="glass rounded-xl px-2 py-3 font-semibold">{t}</li>)}
            </ul>
          </div>
        </div>
      </section>
      <Facts />
      <Section><Heading eyebrow="The platform" title="Everything a rental company needs" /><FeatureGrid /></Section>
      <div className="bg-mist"><Section><Heading eyebrow="Built for your whole team" title="A clear place for everyone who touches a rental" /><Audiences /></Section></div>
      <Section><Heading eyebrow="Getting started" title="Four steps to your first booking" /><Steps /></Section>
      <Trust />
      <CallToAction />
    </>
  )
}

export function FeaturesPage() {
  return (
    <>
      <Seo title="Features | NTS Car Rental System" description="Fleet, bookings, payments, agreements, branches and payroll for car rental companies." path="/features" />
      <Band eyebrow="Features" title="One system from enquiry to returned keys" intro="Each part works with the others, so a booking, its payment, its agreement and its inspection stay together." />
      <Section><FeatureGrid /></Section>
      <CallToAction />
    </>
  )
}

export function HowItWorksPage() {
  return (
    <>
      <Seo title="How it works | NTS Car Rental System" description="From registration to your first online booking." path="/how-it-works" />
      <Band eyebrow="How it works" title="From registration to your first online booking" />
      <Section><Steps /></Section>
      <CallToAction />
    </>
  )
}

export function PricingPage() {
  const { data, isLoading } = usePublicPlans()
  return (
    <>
      <Seo title="Pricing | NTS Car Rental System" description="Subscription plans for car rental companies." path="/pricing" />
      <Band eyebrow="Pricing" title="Plans that grow with your fleet" />
      <Section>
        {isLoading && <Loader variant="block" />}
        {data?.length === 0 && <Empty title="Plans will be published soon" action={<Link to="/contact" className="btn-primary">Contact us for a quote</Link>} />}
        <div className="stagger grid gap-5 md:grid-cols-3">
          {data?.map((pl) => (
            <article key={pl.code} className="card tilt flex flex-col p-7">
              <h2 className="font-semibold text-strong">{pl.name}</h2>
              <p className="display tabular mt-4 text-4xl text-strong">{money(pl.price, pl.currency)}</p>
              <p className="text-sm text-muted">per {pl.billing_period.replace('ly', '')}</p>
              <ul className="mt-6 flex-1 space-y-2.5 border-t border-line pt-6 text-sm text-soft">
                {[pl.trial_days > 0 ? `${pl.trial_days}-day free trial` : null, `${pl.max_vehicles ?? 'Unlimited'} vehicles`, `${pl.max_branches ?? 'Unlimited'} branches`, `${pl.max_staff ?? 'Unlimited'} staff`]
                  .filter(Boolean).map((line) => <li key={line} className="flex gap-2.5"><Check size={16} className="accent-text mt-0.5 shrink-0" />{line}</li>)}
              </ul>
              <Link to="/contact" className="btn-secondary mt-7">Choose {pl.name}</Link>
            </article>
          ))}
        </div>
      </Section>
    </>
  )
}

const FAQ = site.faq as [string, string][]
export function Faqs({ items }: { items: { q: string; a: string }[] }) {
  return (
    <div className="max-w-3xl space-y-3">
      {items.map((f) => (
        <details key={f.q} className="card group px-5 py-4 transition hover:border-edge open:shadow-lift">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-semibold text-strong">{f.q}<span className="text-xl text-muted transition group-open:rotate-45">+</span></summary>
          <p className="mt-3 whitespace-pre-line text-sm text-soft">{f.a}</p>
        </details>
      ))}
    </div>
  )
}

export function FaqPage() {
  return (
    <>
      <Seo title="Frequently asked questions | NTS Car Rental System" description="Answers about using NTS Car Rental System for a car rental business." path="/faq" />
      <Band eyebrow="Support" title="Frequently asked questions" />
      <Section><Faqs items={FAQ.map(([q, a]) => ({ q, a }))} /></Section>
    </>
  )
}

export function AboutPage() {
  return (
    <>
      <Seo title="About us | NTS Car Rental System" description="About NTS Car Rental System, the car rental booking and management platform." path="/about" />
      <Band eyebrow="About us" title="Software built for rental operators" intro="We build software that lets car rental companies run bookings, fleets, payments and staff from one secure platform." />
      <CallToAction />
    </>
  )
}

export function FeedbackPage() {
  const { data: p } = usePlatformPublic()
  const name = p?.platform_name || 'NTS Car Rental System'
  return (
    <>
      <Seo title={`Feedback | ${name}`} description={`Tell us what you think about ${name}.`} path="/feedback" />
      <Band eyebrow="Feedback" title="Tell us what you think" intro="Your feedback helps us improve the platform." />
      <Section><FeedbackForm to="/public/feedback/" recipient={name} privacyPath="/legal/privacy" /></Section>
    </>
  )
}

export function ContactPage() {
  const { data: p } = usePlatformPublic()
  const wa = waDigits(p?.whatsapp_number)
  const cards = [
    p?.contact_email && { icon: Mail, label: 'Email', value: p.contact_email, href: `mailto:${p.contact_email}` },
    p?.contact_phone && { icon: Phone, label: 'Phone', value: p.contact_phone, href: `tel:${p.contact_phone}` },
    wa && { icon: MessageCircle, label: 'WhatsApp', value: p?.whatsapp_number, href: whatsappUrl(p!.whatsapp_number, 'Hello, I would like to register my rental company.') },
  ].filter(Boolean) as { icon: typeof Mail; label: string; value: string; href: string }[]
  return (
    <>
      <Seo title="Contact us | NTS Car Rental System" description="Talk to us about registering your rental company." path="/contact" />
      <Band eyebrow="Contact" title="Talk to us" intro="Tell us about your rental company and what you need." />
      <Section>
        {cards.length > 0 && <ul className="stagger mb-10 grid gap-4 sm:grid-cols-3">
          {cards.map(({ icon: Icon, label, value, href }) => (
            <li key={label}><a href={href} className="card tilt block p-6" {...(href.startsWith('https') ? { target: '_blank', rel: 'noopener noreferrer' } : {})}>
              <Icon size={22} className="accent-text" /><p className="eyebrow mt-4">{label}</p><p className="mt-1 break-words font-semibold text-strong">{value}</p>
            </a></li>
          ))}
        </ul>}
        <ContactForm to="/public/contact/" recipient={p?.platform_name || 'our team'} privacyPath="/legal/privacy" />
      </Section>
    </>
  )
}

export function LegalPage() {
  const { doc } = useParams()
  const title = LEGAL.find(([s]) => s === doc)?.[1]
  if (!title) return <Section><Empty title="This page does not exist" action={<Link to="/" className="btn-primary">Go home</Link>} /></Section>
  const text = LEGAL_TEXT[doc ?? '']
  if (text) return (
    <>
      <Seo title={`${title} | NTS Car Rental System`} description={text.intro} path={`/legal/${doc}`} />
      <Band eyebrow="Legal" title={title} intro={`Last updated ${text.updated}`} />
      <Section>
        <article className="max-w-3xl space-y-8">
          <p className="text-soft">{text.intro}</p>
          {text.sections.map((s) => (
            <section key={s.heading}>
              <h2 className="display text-xl text-strong">{s.heading}</h2>
              {s.text?.map((line) => <p key={line} className="mt-3 text-soft">{line}</p>)}
              {s.list && <ul className="mt-3 list-disc space-y-1.5 pl-5 text-soft">{s.list.map((item) => <li key={item}>{item}</li>)}</ul>}
            </section>
          ))}
        </article>
      </Section>
    </>
  )
  return (
    <>
      <Seo title={title} path={`/legal/${doc}`} />
      <Band eyebrow="Legal" title={title} />
      <Section>
        <div className="max-w-2xl"><Alert tone="warning">This is a placeholder. The platform operator must publish the final text for this page after legal review; it is not legal advice and does not guarantee compliance.</Alert></div>
      </Section>
    </>
  )
}
