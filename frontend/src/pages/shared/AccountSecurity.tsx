// Profile, password, email and session controls. Used by staff, platform administrators and customers.
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, errorText, setAccessToken } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { dateTime, ROLE_LABELS } from '../../ui/format'
import { Card, Field } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'
import { EditableAvatar } from '../../ui/Avatar'

interface Me { full_name: string; phone: string; email: string; address?: string; country?: string }

const profileSchema = z.object({ full_name: z.string().min(2, 'Enter your full name'), phone: z.string().min(7, 'Enter a phone number') })
const passwordSchema = z
  .object({ current_password: z.string().min(1, 'Enter your current password'), new_password: z.string().min(8, 'At least 8 characters'), confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { path: ['confirm'], message: 'Passwords do not match' })

function Profile() {
  const { toast } = useFeedback()
  const { user, refreshUser } = useAuth()
  const me = useQuery({ queryKey: ['auth-me'], queryFn: () => api<Me>('/auth/me/') })
  const f = useForm({ resolver: zodResolver(profileSchema), values: me.data ? { full_name: me.data.full_name, phone: me.data.phone ?? '' } : undefined })
  const save = useMutation({
    mutationFn: (v: z.infer<typeof profileSchema>) => api('/auth/me/', { method: 'PATCH', json: v }),
    onSuccess: async () => { await refreshUser(); me.refetch(); toast('Profile saved.') },
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Card title="Profile" description={`${user?.email} · ${ROLE_LABELS[user?.role ?? ''] ?? ''}`}>
      <div className="mb-5 flex items-center gap-4">
        <EditableAvatar className="size-16 text-lg" />
        <p className="text-sm text-muted">Select your picture to upload a new one, adjust it or remove it.</p>
      </div>
      <form noValidate onSubmit={f.handleSubmit((v) => save.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Full name" placeholder="e.g. Aminata Kamara" error={f.formState.errors.full_name?.message} {...f.register('full_name')} />
        <Field label="Phone" error={f.formState.errors.phone?.message} {...f.register('phone')} />
        <div className="sm:col-span-2"><button className="btn-primary" disabled={save.isPending || !me.data}>{save.isPending ? 'Saving…' : 'Save profile'}</button></div>
      </form>
    </Card>
  )
}

function Password() {
  const { toast } = useFeedback()
  const f = useForm({ resolver: zodResolver(passwordSchema) })
  const e = f.formState.errors
  const save = useMutation({
    mutationFn: (v: z.infer<typeof passwordSchema>) => api('/auth/change-password/', { method: 'POST', json: { current_password: v.current_password, new_password: v.new_password } }),
    onSuccess: () => { f.reset({ current_password: '', new_password: '', confirm: '' }); toast('Password changed. Other devices were signed out.') },
    onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Card title="Password">
      <form noValidate onSubmit={f.handleSubmit((v) => save.mutate(v))} className="grid gap-4 sm:grid-cols-3">
        <Field label="Current password" type="password" autoComplete="current-password" error={e.current_password?.message} {...f.register('current_password')} />
        <Field label="New password" type="password" autoComplete="new-password" error={e.new_password?.message} {...f.register('new_password')} />
        <Field label="Confirm new password" type="password" autoComplete="new-password" error={e.confirm?.message} {...f.register('confirm')} />
        <div className="sm:col-span-3"><button className="btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Change password'}</button></div>
      </form>
    </Card>
  )
}

/** After the server ends every session, drop the local one too and start again from the home page. */
function leave(path: string) {
  setAccessToken(null)
  window.location.assign(path)
}

function Email() {
  const { toast, ask } = useFeedback()
  const { user } = useAuth()
  const [sent, setSent] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const request = useMutation({
    mutationFn: () => api('/auth/change-email/request/', { method: 'POST', json: { new_email: email, password } }),
    onSuccess: () => { setSent(true); setPassword(''); toast('We emailed a code to the new address.') },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const confirm = useMutation({
    mutationFn: () => api('/auth/change-email/confirm/', { method: 'POST', json: { code: code.toUpperCase() } }),
    onSuccess: async () => {
      await ask({ title: 'Email updated', body: 'Please sign in again with your new address.', confirmLabel: 'Continue' })
      leave(user?.tenant_slug && user.role === 'customer' ? `/rentals/${user.tenant_slug}/login` : '/login')
    },
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Card title="Email address" description={`Currently ${user?.email}`}>
      {!sent ? (
        <form onSubmit={(e) => { e.preventDefault(); request.mutate() }} className="grid items-end gap-4 sm:grid-cols-2">
          <Field label="New email address" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          <Field label="Your password" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <div className="sm:col-span-2"><button className="btn-secondary" disabled={request.isPending}>Send verification code</button></div>
        </form>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); confirm.mutate() }} className="grid items-end gap-4 sm:grid-cols-2">
          <Field label={`Code sent to ${email}`} required maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} />
          <div className="flex gap-2"><button className="btn-primary" disabled={confirm.isPending}>Confirm change</button><button type="button" className="btn-ghost" onClick={() => setSent(false)}>Start over</button></div>
        </form>
      )}
    </Card>
  )
}

function Sessions({ canDeactivate }: { canDeactivate: boolean }) {
  const { toast, ask } = useFeedback()
  const { user } = useAuth()
  const q = useQuery({ queryKey: ['sessions'], queryFn: () => api<{ created_at: string; expires_at: string }[]>('/auth/sessions/') })
  const home = user?.tenant_slug && user.role === 'customer' ? `/rentals/${user.tenant_slug}` : '/'
  const everywhere = async () => {
    if (!(await ask({ title: 'Sign out everywhere?', body: 'Every device, including this one, will be signed out.', confirmLabel: 'Sign out everywhere' }))) return
    try { await api('/auth/logout-all/', { method: 'POST' }); leave(home) } catch (e) { toast(errorText(e), 'error') }
  }
  const deactivate = async () => {
    const v = await ask({ title: 'Deactivate your account?', body: 'You will no longer be able to sign in. Booking and payment records are kept.', danger: true, confirmLabel: 'Deactivate', fields: [{ name: 'password', label: 'Your password', type: 'password', required: true }] })
    if (!v) return
    try { await api('/auth/deactivate/', { method: 'POST', json: { password: v.password } }); leave(home) } catch (e) { toast(errorText(e), 'error') }
  }
  return (
    <Card title="Signed-in sessions" actions={<button type="button" className="btn-secondary btn-sm" onClick={everywhere}>Sign out everywhere</button>}>
      <ul className="space-y-2 text-sm text-soft">
        {q.data?.slice(0, 5).map((s, i) => <li key={i} className="flex flex-wrap justify-between gap-2"><span>Signed in {dateTime(s.created_at)}</span><span className="text-muted">expires {dateTime(s.expires_at)}</span></li>)}
      </ul>
      {(q.data?.length ?? 0) > 5 && <p className="mt-2 text-xs text-muted">and {q.data!.length - 5} more.</p>}
      {canDeactivate && <button type="button" className="mt-5 text-sm font-medium text-red-600 hover:underline" onClick={deactivate}>Deactivate my account</button>}
    </Card>
  )
}

export function AccountSecurity() {
  const { user } = useAuth()
  return (
    <div className="space-y-5">
      <Profile />
      <Password />
      <Email />
      <Sessions canDeactivate={user?.role === 'customer'} />
    </div>
  )
}
