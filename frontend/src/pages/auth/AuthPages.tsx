import { useState, type CSSProperties, type ReactNode } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowRight, BarChart3, CalendarCheck, Globe, KeyRound, Lock, Mail, Phone, ShieldCheck, User } from 'lucide-react'
import { api, ApiError, setTenantSlug, errorText } from '../../lib/api'
import { useAuth, websiteOf } from '../../lib/auth'
import { Seo, useCompanyBrand, usePlatformPublic, useTenantSite } from '../../lib/site'
import { BrandMark } from '../../ui/BrandMark'
import { GoogleButton } from '../../ui/GoogleButton'
import { Car3D } from '../../ui/Car3D'
import { ThemeToggle } from '../../ui/ThemeToggle'
import { Alert, Field } from '../../ui/kit'

/** Split-screen frame. On a company's pages it takes the company's name and colour. */
function Shell({ title, intro, children }: { title: string; intro?: string; children: ReactNode }) {
  const { slug } = useParams()
  const { user } = useAuth()
  setTenantSlug(slug ?? null)
  // A company's pages (and a company member changing their password) belong to that company alone.
  const brandSlug = slug ?? user?.tenant_slug ?? undefined
  useCompanyBrand(brandSlug)
  const site = useTenantSite(brandSlug).data
  const platform = usePlatformPublic().data
  const website = brandSlug ? `/rentals/${brandSlug}` : websiteOf(user)
  const style = undefined as CSSProperties | undefined
  const brand = brandSlug ? (site?.name ?? '') : (platform?.platform_name ?? 'NTSCARRENTAL')
  const contact = brandSlug ? { email: site?.contact_email, phone: site?.contact_phone } : { email: platform?.contact_email, phone: platform?.contact_phone }
  return (
    <main style={style} className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <Seo title={brand ? `${title} | ${brand}` : title} noindex />
      <aside className="night sticky top-0 hidden h-screen flex-col justify-between overflow-hidden p-10 text-white lg:flex xl:p-12">
        <Link to={website} className="flex items-center gap-3"><BrandMark className="size-12 shrink-0 rounded-xl" /><span className="display text-lg">{brand}</span></Link>
        <div>
          <p className="display gradient-text max-w-md text-3xl xl:text-4xl">{brandSlug ? 'Your next drive starts here.' : 'Operations, in one clear view.'}</p>
          <Car3D className="mt-4 max-h-[46vh]" />
          <div className="road" />
          <ul className="stagger mt-6 grid grid-cols-3 gap-3">
            {(brandSlug ? [[CalendarCheck, 'Live availability'], [ShieldCheck, 'Secure account'], [KeyRound, 'Quick pickup']] as const
              : [[CalendarCheck, 'Bookings'], [BarChart3, 'Reports'], [ShieldCheck, 'Role access']] as const).map(([Icon, text]) => (
              <li key={text} className="glass rounded-2xl p-3 text-xs font-semibold text-slate-200"><Icon size={18} className="mb-2 text-white" />{text}</li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-slate-500">Secure sign-in. Never share your password or codes.</p>
      </aside>
      <section className="relative flex items-center justify-center bg-mist px-4 py-16 sm:px-6">
        <ThemeToggle className="!absolute right-4 top-4" />
        <div className="w-full max-w-md">
          <Link to={website} className="mb-6 flex items-center justify-center gap-3 lg:hidden"><BrandMark className="size-12 shrink-0 rounded-xl" /><span className="display text-strong">{brand}</span></Link>
          <div className="card rise p-6 !shadow-lift sm:p-8">
            <h1 className="display text-3xl text-strong">{title}</h1>
            <div className="lane mt-4" />
            {intro && <p className="mt-4 text-sm text-muted">{intro}</p>}
            <div className="mt-6">{children}</div>
            <Link to={website} className="btn-secondary mt-4 w-full"><Globe size={16} />{brand ? `Go to ${brand} website` : 'Go to website'}</Link>
            {(contact.email || contact.phone) && <p className="mt-4 break-words text-center text-xs text-muted">Need help? {[contact.email, contact.phone].filter(Boolean).join(' · ')}</p>}
          </div>
        </div>
      </section>
    </main>
  )
}

const Submit = ({ busy, children }: { busy: boolean; children: ReactNode }) => (
  <button disabled={busy} className="btn-primary btn-lg group w-full">
    {busy ? <><span className="size-4 animate-spin rounded-full border-2 border-current border-t-transparent" />Please wait…</> : <>{children}<ArrowRight size={18} className="transition-transform group-hover:translate-x-1" /></>}
  </button>
)

const loginSchema = z.object({ email: z.string().email('Enter a valid email'), password: z.string().min(1, 'Enter your password') })

export function LoginPage() {
  const { slug } = useParams()
  const { login, google } = useAuth()
  const nav = useNavigate()
  const [err, setErr] = useState('')
  const [companies, setCompanies] = useState<{ slug: string; name: string }[]>([])
  const [needsCode, setNeedsCode] = useState(false)
  const [otp, setOtp] = useState('')
  const [chosen, setChosen] = useState<string>()
  const [googleToken, setGoogleToken] = useState('') // kept while the authenticator code is asked for
  const f = useForm({ resolver: zodResolver(loginSchema) })
  const enter = async (attempt: () => ReturnType<typeof login>) => {
    setErr('')
    try {
      const u = await attempt()
      nav(
        u.must_change_password ? '/change-password'
          : u.role === 'platform_admin' ? '/platform'
          : u.role !== 'customer' ? '/company'
          : !u.is_email_verified ? `/rentals/${slug ?? u.tenant_slug}/verify-email?email=${encodeURIComponent(u.email)}`
          : `/rentals/${slug ?? u.tenant_slug}/account`,
      )
    } catch (e) {
      if (e instanceof ApiError && e.code === 'choose_company') setCompanies(e.details as { slug: string; name: string }[])
      else if (e instanceof ApiError && e.code === 'two_factor_required') {
        setNeedsCode(true)
        if (needsCode) setErr(errorText(e)) // a code was sent and refused
      }
      else setErr(errorText(e))
    }
  }
  const signIn = (v: z.infer<typeof loginSchema>, company = chosen) => {
    setChosen(company)
    return enter(() => login(v.email, v.password, company, needsCode ? otp.trim() : undefined))
  }
  const withGoogle = (token: string) => {
    setGoogleToken(token)
    return enter(() => google(token, false, needsCode ? otp.trim() : undefined))
  }
  const onSubmit = (e: React.FormEvent) => {
    if (googleToken && needsCode) { e.preventDefault(); return withGoogle(googleToken) }
    return f.handleSubmit((v) => signIn(v))(e)
  }
  return (
    <Shell title="Sign in">
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <Field icon={<Mail size={17} />} label="Email" type="email" autoComplete="username" error={f.formState.errors.email?.message} {...f.register('email')} />
        <Field icon={<Lock size={17} />} label="Password" placeholder="Enter your password" type="password" autoComplete="current-password" error={f.formState.errors.password?.message} {...f.register('password')} />
        <p className="text-right text-sm"><Link className="link" to={slug ? `/rentals/${slug}/forgot-password` : '/forgot-password'}>Forgot your password?</Link></p>
        {needsCode && <Field icon={<KeyRound size={17} />} label="Code from your authenticator app" placeholder="6 digits, or a backup code" required autoFocus autoComplete="one-time-code" maxLength={20} value={otp} onChange={(e) => setOtp(e.target.value)} />}
        {err && <Alert tone="error">{err}</Alert>}
        <Submit busy={f.formState.isSubmitting}>Sign in</Submit>
      </form>
      {companies.length > 0 && (
        <div className="mt-5 space-y-2" role="group" aria-label="Choose a company">
          <p className="text-sm text-muted">You have an account with more than one company. Choose which to open.</p>
          {companies.map((c) => <button key={c.slug} type="button" className="btn-secondary w-full" onClick={() => signIn(f.getValues() as z.infer<typeof loginSchema>, c.slug)}>{c.name}</button>)}
        </div>
      )}
      {/* Everyone with an account: Google proves the address, and two-step sign-in is still asked for. */}
      <GoogleButton text="signin_with" onToken={withGoogle} />
      {slug && <p className="mt-6 text-center text-sm text-muted">New here? <Link className="link" to={`/rentals/${slug}/register`}>Create an account</Link></p>}
    </Shell>
  )
}

export function ForgotPasswordPage() {
  const { slug } = useParams()
  const [fromEmail] = useState(() => new URLSearchParams(window.location.search).get('step') === 'code')
  const [step, setStep] = useState<'email' | 'code' | 'done'>(fromEmail ? 'code' : 'email')
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (path: string, json: object, next: 'code' | 'done') => {
    setErr(''); setBusy(true)
    try { await api(path, { method: 'POST', json }); setStep(next) } catch (x) { setErr(errorText(x)) } finally { setBusy(false) }
  }
  const login = slug ? `/rentals/${slug}/login` : '/login'
  return (
    <Shell title={step === 'done' ? 'Password updated' : 'Reset your password'}
           intro={step === 'email' ? 'Enter your email address and we will send you a code.' : step !== 'code' ? undefined : fromEmail ? 'Enter your email, the code we sent you and a new password.' : `If an account exists for ${email}, a code is on its way.`}>
      {step === 'email' && (
        <form onSubmit={(e) => { e.preventDefault(); run('/auth/password-reset/request/', { email }, 'code') }} className="space-y-4">
          <Field icon={<Mail size={17} />} label="Email" type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
          {err && <Alert tone="error">{err}</Alert>}
          <Submit busy={busy}>Send code</Submit>
        </form>
      )}
      {step === 'code' && (
        <form onSubmit={(e) => {
          e.preventDefault()
          if (password !== confirm) return setErr('Passwords do not match.')
          run('/auth/password-reset/confirm/', { email, code: code.toUpperCase(), new_password: password }, 'done')
        }} className="space-y-4">
          {fromEmail && <Field icon={<Mail size={17} />} label="Email" type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />}
          <Field icon={<KeyRound size={17} />} label="Code from the email" placeholder="6-character code" required maxLength={6} autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
          <Field icon={<Lock size={17} />} label="New password" type="password" required minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <Field icon={<Lock size={17} />} label="Confirm new password" placeholder="Repeat the new password" type="password" required autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          {err && <Alert tone="error">{err}</Alert>}
          <Submit busy={busy}>Set new password</Submit>
          <button type="button" className="btn-ghost w-full" onClick={() => { setStep('email'); setErr('') }}>Use a different email</button>
        </form>
      )}
      {step === 'done' && <><Alert tone="success">You can now sign in with your new password. Other sessions were signed out.</Alert><Link to={login} className="btn-primary btn-lg mt-5 w-full">Sign in</Link></>}
      {step !== 'done' && <p className="mt-6 text-center text-sm"><Link className="link" to={login}>Back to sign in</Link></p>}
    </Shell>
  )
}

const registerSchema = z
  .object({
    full_name: z.string().min(2, 'Enter your full name'),
    email: z.string().email('Enter a valid email'),
    phone: z.string().min(7, 'Enter your phone number'),
    country: z.string().length(2, 'Use a 2-letter country code, e.g. SL'),
    password: z.string().min(8, 'At least 8 characters'),
    confirm_password: z.string(),
    accept_terms: z.literal(true, { error: 'Tick the box to agree before creating your account' }),
  })
  .refine((v) => v.password === v.confirm_password, { path: ['confirm_password'], message: 'Passwords do not match' })

export function RegisterPage() {
  const { slug } = useParams()
  const { google } = useAuth()
  const nav = useNavigate()
  const [err, setErr] = useState('')
  const f = useForm({ resolver: zodResolver(registerSchema) })
  const e = f.formState.errors
  const site = useTenantSite(slug).data
  // The company's own policies, where it has published any.
  const own = ([['terms', 'terms'], ['privacy', 'privacy policy']] as const).filter(([key]) => site?.site.policies[key])
  const onSubmit = f.handleSubmit(async (v) => {
    setErr('')
    try {
      await api('/auth/register/', { method: 'POST', json: v })
      nav(`/rentals/${slug}/verify-email?email=${encodeURIComponent(v.email)}`)
    } catch (x) {
      setErr(errorText(x))
    }
  })
  return (
    <Shell title="Create your account">
      <form onSubmit={onSubmit} noValidate className="grid gap-4 sm:grid-cols-2">
        <Field className="sm:col-span-2" icon={<User size={17} />} label="Full name" placeholder="e.g. Aminata Kamara" autoComplete="name" error={e.full_name?.message} {...f.register('full_name')} />
        <Field className="sm:col-span-2" icon={<Mail size={17} />} label="Email" type="email" autoComplete="email" error={e.email?.message} {...f.register('email')} />
        <Field icon={<Phone size={17} />} label="Phone" autoComplete="tel" placeholder="+23277000000" error={e.phone?.message} {...f.register('phone')} />
        <Field icon={<Globe size={17} />} label="Country code" placeholder="SL" maxLength={2} error={e.country?.message} {...f.register('country')} />
        <Field icon={<Lock size={17} />} label="Password" type="password" autoComplete="new-password" error={e.password?.message} {...f.register('password')} />
        <Field icon={<Lock size={17} />} label="Confirm password" placeholder="Repeat the password" type="password" autoComplete="new-password" error={e.confirm_password?.message} {...f.register('confirm_password')} />
        <div className="sm:col-span-2">
          {/* The documents open in a new tab so nothing typed here is lost. */}
          <label className="check"><input type="checkbox" required aria-invalid={!!e.accept_terms} {...f.register('accept_terms')} /><span>I agree to the <Link className="link" to={slug ? `/rentals/${slug}/policies/terms` : '/legal/terms'} target="_blank">Terms and Conditions</Link> and <Link className="link" to={slug ? `/rentals/${slug}/policies/privacy` : '/legal/privacy'} target="_blank">Privacy Policy</Link></span></label>
          {site && own.length > 0 && (
            <p className="mt-1 text-xs text-muted">{site.name} also publishes its own {own.map(([key, label], i) => (
              <span key={key}>{i > 0 && ' and '}<Link className="link" to={`/rentals/${slug}/policies/${key}`} target="_blank">{label}</Link></span>
            ))}.</p>
          )}
          {e.accept_terms && <p className="mt-1 text-xs font-medium text-red-600">{e.accept_terms.message}</p>}
        </div>
        {err && <div className="sm:col-span-2"><Alert tone="error">{err}</Alert></div>}
        <div className="sm:col-span-2"><Submit busy={f.formState.isSubmitting}>Create account</Submit></div>
      </form>
      {/* Signing up with Google needs no agreement tick, and none is recorded. */}
      <GoogleButton text="signup_with" onToken={async (token) => {
        setErr('')
        try {
          await google(token, false)
          nav(`/rentals/${slug}/account`)
        } catch (x) {
          setErr(errorText(x))
        }
      }} />
      <p className="mt-6 text-center text-sm text-muted">Already registered? <Link className="link" to={`/rentals/${slug}/login`}>Sign in</Link></p>
    </Shell>
  )
}

const codeSchema = z.object({ email: z.string().email('Enter a valid email'), code: z.string().length(6, 'Enter the 6-character code') })

export function VerifyEmailPage() {
  const { slug } = useParams()
  const [err, setErr] = useState('')
  const [note, setNote] = useState('')
  const [ok, setOk] = useState(false)
  const f = useForm({ resolver: zodResolver(codeSchema), defaultValues: { email: new URLSearchParams(location.search).get('email') ?? '', code: '' } })
  const onSubmit = f.handleSubmit(async (v) => {
    setErr('')
    try {
      await api('/auth/verify-email/', { method: 'POST', json: { ...v, code: v.code.toUpperCase() } })
      setOk(true)
    } catch (x) {
      setErr(errorText(x))
    }
  })
  const resend = async () => {
    setErr(''); setNote('')
    try {
      await api('/auth/resend-code/', { method: 'POST', json: { email: f.getValues('email') } })
      setNote('If that account needs a code, a new one was sent.')
    } catch (x) {
      setErr(errorText(x))
    }
  }
  if (ok) return <Shell title="Email verified"><Alert tone="success">Your address is confirmed.</Alert><Link className="btn-primary btn-lg mt-5 w-full" to={`/rentals/${slug}/login`}>Continue to sign in</Link></Shell>
  return (
    <Shell title="Verify your email" intro="Enter the 6-character code we emailed you.">
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <Field icon={<Mail size={17} />} label="Email" type="email" error={f.formState.errors.email?.message} {...f.register('email')} />
        <Field icon={<KeyRound size={17} />} label="Verification code" placeholder="6-character code" maxLength={6} autoComplete="one-time-code" error={f.formState.errors.code?.message} {...f.register('code')} />
        {err && <Alert tone="error">{err}</Alert>}
        {note && <Alert tone="info">{note}</Alert>}
        <Submit busy={f.formState.isSubmitting}>Verify</Submit>
      </form>
      <button type="button" onClick={resend} className="btn-ghost mt-3 w-full">Resend code</button>
    </Shell>
  )
}

const changeSchema = z
  .object({ current_password: z.string().min(1, 'Enter your current password'), new_password: z.string().min(8, 'At least 8 characters'), confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { path: ['confirm'], message: 'Passwords do not match' })

export function ChangePasswordPage() {
  const nav = useNavigate()
  const { user, refreshUser } = useAuth()
  const [err, setErr] = useState('')
  const f = useForm({ resolver: zodResolver(changeSchema) })
  const e = f.formState.errors
  const onSubmit = f.handleSubmit(async (v) => {
    setErr('')
    if (!user) return setErr('Your session ended. Please sign in again.')
    try {
      await api('/auth/change-password/', { method: 'POST', json: { current_password: v.current_password, new_password: v.new_password } })
      const me = await refreshUser() // the session must learn the temporary-password flag is cleared
      nav(me.role === 'platform_admin' ? '/platform' : me.role === 'customer' ? `/rentals/${me.tenant_slug}/account` : '/company')
    } catch (x) {
      setErr(errorText(x))
    }
  })
  return (
    <Shell title="Choose a new password" intro="For your security you must replace the temporary password before continuing.">
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <Field icon={<Lock size={17} />} label="Current (temporary) password" placeholder="The password from your email" type="password" autoComplete="current-password" error={e.current_password?.message} {...f.register('current_password')} />
        <Field icon={<Lock size={17} />} label="New password" type="password" autoComplete="new-password" error={e.new_password?.message} {...f.register('new_password')} />
        <Field icon={<Lock size={17} />} label="Confirm new password" placeholder="Repeat the new password" type="password" autoComplete="new-password" error={e.confirm?.message} {...f.register('confirm')} />
        {err && <Alert tone="error">{err}</Alert>}
        <Submit busy={f.formState.isSubmitting}>Update password</Submit>
      </form>
    </Shell>
  )
}
