import { useDeferredValue, useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, Navigate } from 'react-router-dom'
import { BarChart3, Database, Landmark, Activity, Building2, CalendarDays, Car, DatabaseBackup, ExternalLink, History, LayoutDashboard, Layers, Mail, Plus, ReceiptText, Settings, ShieldAlert, ThumbsUp, Users } from 'lucide-react'
import { api, ApiError, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { useUnreadMessages } from '../../lib/contactMessages'
import { ColorField } from '../../ui/ColorPicker'
import { useUnreadFeedback } from '../../lib/siteFeedback'
import { BarList, ColumnChart, Donut } from '../../ui/charts'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, Field, PageHeader, Pager, SearchBox, Select, Stat, StatGrid } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { AppShell, type NavGroup } from '../../ui/shell'
import { DataTable } from '../../ui/table'
import { MonimeForm } from '../../ui/MonimeForm'
import { PhoneController } from '../../ui/PhoneField'

interface Tenant {
  id: string; name: string; slug: string; status: 'trial' | 'active' | 'suspended' | 'deleted'; country: string
  primary_color: string; secondary_color: string; address: string; registration_number: string
  contact_email: string; contact_phone: string; plan: string | null
  admin_email: string | null; admin_full_name: string | null; plan_name: string | null; created_at: string
}
interface Dashboard {
  companies: { total: number; active: number; suspended: number; trial: number }
  customers_total: number
  vehicles_total: number
  reservations: { total: number; active: number; completed: number; cancelled: number }
  registration_trend: { month: string; count: number }[]
  recent_registrations: Tenant[]
  security: { failed_logins_24h: number }
  subscription_revenue: { currency: string; total: string }[]
}
interface Plan { id: string; name: string; code: string; billing_period: string; price: string; currency: string; trial_days: number; max_vehicles: number; max_branches: number; max_staff: number; storage_mb: number; is_active: boolean; lifecycle?: 'active' | 'inactive' | 'archived'; description?: string; features?: Record<string, boolean> }

export function PlatformLayout() {
  const { user } = useAuth()
  const unread = useUnreadMessages(user?.role === 'platform_admin' && !user.must_change_password)
  const unreadFeedback = useUnreadFeedback(user?.role === 'platform_admin' && !user.must_change_password)
  if (!user) return <Navigate to="/login" replace />
  if (user.must_change_password) return <Navigate to="/change-password" replace />
  if (user.role !== 'platform_admin') return <Navigate to="/" replace />
  const groups: NavGroup[] = [
    { title: 'Platform', items: [
      { to: '/platform', label: 'Dashboard', icon: <LayoutDashboard size={17} />, end: true },
      { to: '/platform/companies', label: 'Companies', icon: <Building2 size={17} /> },
      { to: '/platform/plans', label: 'Plans', icon: <Layers size={17} /> },
      { to: '/platform/team', label: 'Platform team', icon: <Users size={17} /> },
      { to: '/platform/data', label: 'Company data', icon: <Database size={17} /> },
      { to: '/platform/analytics', label: 'Analytics', icon: <BarChart3 size={17} /> },
      { to: '/platform/billing', label: 'Billing', icon: <ReceiptText size={17} /> },
      { to: '/platform/withdrawals', label: 'Revenue withdrawals', icon: <Landmark size={17} /> },
      { to: '/platform/messages', label: 'Messages', icon: <Mail size={17} />, count: unread },
      { to: '/platform/feedback', label: 'Feedback', icon: <ThumbsUp size={17} />, count: unreadFeedback },
    ] },
    { title: 'System', items: [
      { to: '/platform/settings', label: 'Settings', icon: <Settings size={17} /> },
      { to: '/platform/backups', label: 'Backups', icon: <DatabaseBackup size={17} /> },
      { to: '/platform/health', label: 'System health', icon: <Activity size={17} /> },
      { to: '/platform/audit', label: 'Audit log', icon: <History size={17} /> },
    ] },
  ]
  return <AppShell groups={groups} brand="NTS Car Rental System" home="/platform" accountPath="/platform/account" website="/" />
}

export function PlatformDashboard() {
  const q = useQuery({ queryKey: ['platform-dashboard'], queryFn: () => api<Dashboard>('/platform/dashboard/') })
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Alert tone="error">{errorText(q.error)}</Alert>
  const d = q.data
  const r = d.reservations
  return (
    <div className="space-y-5">
      <PageHeader title="Platform overview" actions={<Link to="/platform/companies?new=1" className="btn-primary"><Plus size={16} />Register company</Link>} />
      <StatGrid>
        <Stat tone="dark" label="Companies" value={d.companies.total} hint={`${d.companies.active} active · ${d.companies.trial} on trial`} icon={<Building2 size={18} />} />
        <Stat label="Customers" value={d.customers_total} icon={<Users size={18} />} />
        <Stat label="Vehicles" value={d.vehicles_total} icon={<Car size={18} />} />
        <Stat label="Reservations" value={r.total} hint={`${r.active} active now`} icon={<CalendarDays size={18} />} />
        <Stat label="Suspended companies" value={d.companies.suspended} />
        <Stat label="Subscription revenue" value={d.subscription_revenue.length ? d.subscription_revenue.map((x) => money(x.total, x.currency)).join(' + ') : '—'} hint="Paid plan invoices" icon={<ReceiptText size={18} />} />
        <Stat label="Failed sign-ins (24h)" value={d.security.failed_logins_24h} icon={<ShieldAlert size={18} />} />
      </StatGrid>
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Company registrations" className="lg:col-span-2">
          <ColumnChart label="Registrations" rows={d.registration_trend.map((x) => ({ label: x.month, value: String(x.count) }))} />
        </Card>
        <Card title="Companies by status">
          <Donut caption="companies" segments={[{ label: 'Active', value: d.companies.active }, { label: 'Trial', value: d.companies.trial }, { label: 'Suspended', value: d.companies.suspended }]} />
        </Card>
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card title="Reservation outcomes">
          <BarList empty="No reservations yet" rows={[['Active', r.active], ['Completed', r.completed], ['Cancelled', r.cancelled]].filter(([, n]) => Number(n) > 0).map(([label, n]) => ({ label: String(label), value: String(n) }))} />
        </Card>
        <Card title="Recent registrations" actions={<Link to="/platform/companies" className="link text-sm">All companies</Link>} flush>
          <DataTable caption="Recent registrations" rows={d.recent_registrations} rowKey={(t) => t.id} empty={{ title: 'No companies yet' }}
            columns={[
              { header: 'Company', cell: (t) => <span className="font-semibold text-strong">{t.name}</span> },
              { header: 'Registered', cell: (t) => date(t.created_at) },
              { header: 'Status', cell: (t) => <Badge status={t.status} /> },
            ]} />
        </Card>
      </div>
    </div>
  )
}

const schema = z.object({
  name: z.string().min(2, 'Enter the company name'),
  slug: z.string().regex(/^[a-z0-9-]*$/, 'Lowercase letters, digits, hyphens').optional(),
  admin_full_name: z.string().min(2, 'Enter the administrator name'),
  admin_email: z.string().email('Enter a valid email'),
  admin_phone: z.string().min(7, 'Enter a phone number'),
  country: z.string().length(2, '2-letter code, e.g. SL'),
  address: z.string().optional(),
  registration_number: z.string().optional(),
  primary_color: z.string().regex(/^#[0-9a-fA-F]{6}$/, 'Use a hex colour'),
  secondary_color: z.string().regex(/^#[0-9a-fA-F]{6}$/, 'Use a hex colour'),
  plan: z.string().optional(),
})

const usePlans = () => useQuery({ queryKey: ['plans'], queryFn: () => fetchAll<Plan>('/platform/plans/') })

function NewCompany({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [err, setErr] = useState('')
  const plans = usePlans()
  const f = useForm({ resolver: zodResolver(schema), defaultValues: { primary_color: '#1D4ED8', secondary_color: '#0F172A', plan: '' } })
  const e = f.formState.errors
  const m = useMutation({
    mutationFn: ({ plan, ...v }: z.infer<typeof schema>) => api('/platform/tenants/', { method: 'POST', json: { ...v, ...(plan ? { plan } : {}) } }),
    onSuccess: () => { toast('Company registered and onboarding email sent.'); qc.invalidateQueries({ queryKey: ['tenants'] }); onClose() },
    onError: (x) => setErr(errorText(x)),
  })
  return (
    <Modal wide title="Register a company" description="The administrator receives their sign-in details by email." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => { setErr(''); m.mutate(v) })} noValidate className="grid gap-4 sm:grid-cols-2">
        <Field label="Company name" placeholder="e.g. Freetown Car Hire" required error={e.name?.message} {...f.register('name')} />
        <Field label="URL name" placeholder="Generated if empty" error={e.slug?.message} {...f.register('slug')} />
        <Field label="Administrator full name" placeholder="e.g. Aminata Kamara" required error={e.admin_full_name?.message} {...f.register('admin_full_name')} />
        <Field label="Administrator email" type="email" required error={e.admin_email?.message} {...f.register('admin_email')} />
        <PhoneController control={f.control} name="admin_phone" label="Administrator phone" required />
        <Field label="Country code" required placeholder="SL" maxLength={2} error={e.country?.message} {...f.register('country')} />
        <Field label="Business address" placeholder="Street, area and town" {...f.register('address')} />
        <Field label="Registration number" placeholder="Business registration number" {...f.register('registration_number')} />
        <ColorField control={f.control} name="primary_color" label="Primary colour" hint="Buttons, highlights and tints across the company's website and system." />
        <ColorField control={f.control} name="secondary_color" label="Secondary colour" hint="Dark panels: sidebar, banners and footer." />
        <Select label="Plan" {...f.register('plan')}><option value="">No plan</option>{plans.data?.results.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>
        {err && <div className="sm:col-span-2"><Alert tone="error">{err}</Alert></div>}
        <button disabled={m.isPending} className="btn-primary sm:col-span-2">{m.isPending ? 'Registering…' : 'Register and send onboarding email'}</button>
      </form>
    </Modal>
  )
}

function EditCompany({ tenant, onClose }: { tenant: Tenant; onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const plans = usePlans()
  const { name, country, address, registration_number, contact_email, contact_phone, primary_color, secondary_color } = tenant
  const values = { name, country, address, registration_number, contact_email, contact_phone, primary_color, secondary_color, plan: tenant.plan ?? '' }
  const f = useForm({ defaultValues: values, values: plans.data ? values : undefined, resetOptions: { keepDirtyValues: true } })
  const save = useMutation({
    mutationFn: (v: typeof values) => api(`/platform/tenants/${tenant.id}/`, { method: 'PATCH', json: { ...v, plan: v.plan || null } }),
    onSuccess: () => { toast('Company updated.'); qc.invalidateQueries({ queryKey: ['tenants'] }); onClose() },
    onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal wide title={tenant.name} description={`/rentals/${tenant.slug} · registered ${date(tenant.created_at)}`} onClose={onClose}>
      <p className="mb-4 text-sm">Administrator: <b>{tenant.admin_full_name ?? '—'}</b> {tenant.admin_email && `· ${tenant.admin_email}`}</p>
      <form onSubmit={f.handleSubmit((v) => save.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Company name" placeholder="e.g. Freetown Car Hire" required {...f.register('name')} />
        <Field label="Country code" placeholder="SL" required maxLength={2} {...f.register('country')} />
        <Field label="Contact email" type="email" {...f.register('contact_email')} />
        <PhoneController control={f.control} name="contact_phone" label="Contact phone" />
        <Field label="Business address" placeholder="Street, area and town" {...f.register('address')} />
        <Field label="Registration number" placeholder="Business registration number" {...f.register('registration_number')} />
        <ColorField control={f.control} name="primary_color" label="Primary colour" />
        <ColorField control={f.control} name="secondary_color" label="Secondary colour" />
        <Select label="Plan" {...f.register('plan')}><option value="">No plan</option>{plans.data?.results.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>
        <div className="flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button disabled={save.isPending} className="btn-primary">{save.isPending ? 'Saving…' : 'Save changes'}</button>
        </div>
      </form>
      <div className="mt-6 border-t border-line pt-5"><h3 className="mb-3 font-semibold text-strong">Payment account (Monime)</h3><MonimeForm path={`/monime/tenants/${tenant.id}/`} /></div>
    </Modal>
  )
}

export function CompaniesPage() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [adding, setAdding] = useState(() => new URLSearchParams(window.location.search).get('new') === '1')
  const [editing, setEditing] = useState<Tenant | null>(null)
  const [status, setStatus] = useState('')
  const [term, setTerm] = useState('')
  const search = useDeferredValue(term.trim())
  const q = usePage<Tenant>(['tenants'], `/platform/tenants/?${new URLSearchParams({ status, search })}`)
  const act = useMutation({
    mutationFn: ({ t, verb, reason }: { t: Tenant; verb: string; reason: string }) => api(`/platform/tenants/${t.id}/${verb}/`, { method: 'POST', json: { reason } }),
    onSuccess: () => { toast('Company status updated.'); qc.invalidateQueries({ queryKey: ['tenants'] }) },
    onError: (x) => toast(errorText(x), 'error'),
  })
  const askAct = async (t: Tenant, verb: 'suspend' | 'reactivate' | 'delete' | 'restore') => {
    const needsReason = verb === 'suspend' || verb === 'delete'
    const titles = { suspend: 'Suspend', reactivate: 'Reactivate', delete: 'Delete', restore: 'Restore' }
    const bodies = { suspend: 'Staff and customers are blocked at once. All data is kept.', reactivate: 'Staff and customers can sign in again.', delete: 'The company is removed from the lists and its website shows "no longer available". Every record is kept and it can be restored.', restore: 'The company comes back suspended. Reactivate it when you are ready.' }
    const v = await ask({ title: `${titles[verb]} ${t.name}?`, body: bodies[verb], danger: verb === 'suspend' || verb === 'delete', confirmLabel: titles[verb], fields: needsReason ? [{ name: 'reason', label: 'Reason (kept in the history, never shown to visitors)', type: 'textarea', required: true }] : undefined })
    if (v) act.mutate({ t, verb, reason: v.reason ?? '' })
  }
  return (
    <>
      <PageHeader title="Companies" actions={<button type="button" className="btn-primary" onClick={() => setAdding(true)}><Plus size={16} />Register company</button>} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Search companies" placeholder="Company name or admin email" value={term} onChange={setTerm} />
        <select aria-label="Filter by status" className="input !mt-0 !w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{['trial', 'active', 'suspended', 'deleted'].map((s) => <option key={s} value={s}>{words(s)}</option>)}
        </select>
      </div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Companies" rows={q.rows} loading={q.isLoading} rowKey={(t) => t.id} empty={{ title: 'No companies found', icon: <Building2 size={20} /> }}
          columns={[
            { header: 'Company', cell: (t) => <span><span className="font-semibold text-strong">{t.name}</span><a className="link block text-xs font-normal" href={`/rentals/${t.slug}`} target="_blank" rel="noopener noreferrer">/rentals/{t.slug} <ExternalLink size={11} className="inline" /></a></span> },
            { header: 'Administrator', cell: (t) => t.admin_email ?? '—' },
            { header: 'Plan', cell: (t) => t.plan_name ?? '—' },
            { header: 'Status', cell: (t) => <Badge status={t.status} /> },
            { header: '', align: 'right', cell: (t) => (
              <span className="flex justify-end gap-2">
                {t.status !== 'deleted' && <button type="button" className="btn-secondary btn-sm" onClick={() => setEditing(t)}>Edit</button>}
                {t.status === 'deleted'
                  ? <button type="button" className="btn-ghost btn-sm" onClick={() => askAct(t, 'restore')}>Restore</button>
                  : <>
                      <button type="button" className="btn-ghost btn-sm" onClick={() => askAct(t, t.status === 'suspended' ? 'reactivate' : 'suspend')}>{t.status === 'suspended' ? 'Reactivate' : 'Suspend'}</button>
                      <button type="button" className="btn-ghost btn-sm !text-red-600" onClick={() => askAct(t, 'delete')}>Delete</button>
                    </>}
              </span>
            ) },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
      {adding && <NewCompany onClose={() => setAdding(false)} />}
      {editing && <EditCompany tenant={editing} onClose={() => setEditing(null)} />}
    </>
  )
}

type PlanForm = Omit<Plan, 'id' | 'is_active'> & { is_active: boolean }
const PLAN_DEFAULTS: PlanForm = { name: '', code: '', billing_period: 'monthly', price: '', currency: 'SLE', trial_days: 14, max_vehicles: 10, max_branches: 1, max_staff: 5, storage_mb: 500, is_active: true, features: { payroll: true, reports: true } }

function PlanModal({ plan, onClose }: { plan: Plan | null; onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const f = useForm<PlanForm>({ defaultValues: plan ? { ...plan, features: { payroll: true, reports: true, ...plan.features } } : PLAN_DEFAULTS })
  const { ask } = useFeedback()
  const save = useMutation({
    mutationFn: async (v: PlanForm) => {
      if (!plan) return api('/platform/plans/', { method: 'POST', json: v })
      const url = `/platform/plans/${plan.id}/`
      const priced = String(v.price) !== String(plan.price) || v.currency !== plan.currency || v.billing_period !== plan.billing_period
      if (!priced) return api(url, { method: 'PATCH', json: v })
      const r = await ask({ title: 'Why is the price changing?', body: 'The reason is kept in the plan\'s price history. Invoices already issued keep their amount.', confirmLabel: 'Continue', fields: [{ name: 'reason', label: 'Reason', type: 'textarea', required: true }, { name: 'effective_date', label: 'Effective from', type: 'date' }] })
      if (!r) throw new Error('cancelled')
      const json = { ...v, reason: r.reason, effective_date: r.effective_date || undefined }
      try { return await api(url, { method: 'PATCH', json }) } catch (e) {
        if (e instanceof ApiError && e.code === 'confirm_subscribers') {
          if (!(await ask({ title: 'Companies are on this plan', body: e.message, danger: true, confirmLabel: 'Change the price' }))) throw new Error('cancelled')
          return api(url, { method: 'PATCH', json: { ...json, confirm_subscribers: true } })
        }
        throw e
      }
    },
    onSuccess: () => { toast('Plan saved.'); qc.invalidateQueries({ queryKey: ['plans'] }); onClose() },
    onError: (x) => { if ((x as Error).message !== 'cancelled') toast(errorText(x), 'error') },
  })
  const num = (label: string, name: 'trial_days' | 'max_vehicles' | 'max_branches' | 'max_staff' | 'storage_mb') =>
    <Field label={label} required type="number" min={0} {...f.register(name, { valueAsNumber: true })} />
  return (
    <Modal wide title={plan ? `Edit ${plan.name}` : 'Add a plan'} description="Active plans are listed on the public pricing page." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => save.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" required {...f.register('name')} />
        <Field label="Code" required placeholder="e.g. starter" {...f.register('code')} />
        <Field label="Price" required inputMode="decimal" placeholder="0.00" {...f.register('price')} />
        <Field label="Currency" required maxLength={3} {...f.register('currency')} />
        <Field label="Description" className="sm:col-span-2" maxLength={300} {...f.register('description')} />
        <Select label="Billing period" {...f.register('billing_period')}><option value="monthly">Monthly</option><option value="annual">Annual</option></Select>
        {num('Trial days', 'trial_days')}
        {num('Maximum vehicles', 'max_vehicles')}
        {num('Maximum branches', 'max_branches')}
        {num('Maximum staff', 'max_staff')}
        {num('Storage (MB)', 'storage_mb')}
        <fieldset className="sm:col-span-2"><legend className="label">Features included</legend>
          <div className="mt-1 flex flex-wrap gap-x-6 gap-y-2">
            <label className="check"><input type="checkbox" {...f.register('features.payroll')} />Payroll and payslips</label>
            <label className="check"><input type="checkbox" {...f.register('features.reports')} />Reports and exports</label>
          </div>
        </fieldset>
        <label className="check sm:col-span-2"><input type="checkbox" {...f.register('is_active')} />Offer this plan</label>
        <button disabled={save.isPending} className="btn-primary sm:col-span-2">{save.isPending ? 'Saving…' : 'Save plan'}</button>
      </form>
    </Modal>
  )
}

interface PlanDetails { stats: { total: number; trial: number; active: number; suspended: number; paid_invoices: number; revenue: string; currency: string }; usage: { subscribers: number; invoices: number }; price_history: { previous_price: string; new_price: string; previous_currency: string; new_currency: string; effective_date: string; reason: string; at: string; by: string; subscribers: number }[] }

function PlanDetailsModal({ plan, onClose }: { plan: Plan; onClose: () => void }) {
  const q = useQuery({ queryKey: ['plan-details', plan.id], queryFn: () => api<PlanDetails>(`/platform/plans/${plan.id}/details/`) })
  const d = q.data
  return (
    <Modal wide title={`${plan.name}: subscribers and price history`} onClose={onClose}>
      {q.isLoading && <Loader />}
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {d && (
        <div className="space-y-5">
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {([['Companies', d.stats.total], ['On trial', d.stats.trial], ['Active', d.stats.active], ['Revenue', money(d.stats.revenue, d.stats.currency)]] as [string, string | number][]).map(([k, v]) => <div key={k} className="rounded-xl bg-mist p-3"><dt className="eyebrow">{k}</dt><dd className="tabular mt-1 font-semibold">{v}</dd></div>)}
          </dl>
          <div>
            <h3 className="eyebrow mb-2">Price history</h3>
            {d.price_history.length === 0 ? <p className="text-sm text-muted">The price has not changed.</p> : (
              <ul className="divide-y divide-line text-sm">{d.price_history.map((h) => <li key={h.at} className="py-2"><b className="tabular">{money(h.previous_price, h.previous_currency)} → {money(h.new_price, h.new_currency)}</b> · from {date(h.effective_date)}<span className="block text-xs text-muted">{h.reason} · {h.by} · {date(h.at)} · {h.subscribers} companies on the plan</span></li>)}</ul>
            )}
          </div>
        </div>
      )}
    </Modal>
  )
}

export function PlansPage() {
  const [editing, setEditing] = useState<Plan | 'new' | null>(null)
  const [viewing, setViewing] = useState<Plan | null>(null)
  const [showArchived, setShowArchived] = useState(false)
  const plans = usePlans()
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const run = async (p: Plan, verb: 'archive' | 'restore' | 'delete' | 'migrate') => {
    try {
      if (verb === 'delete') {
        if (!(await ask({ title: `Delete ${p.name} (${p.code})?`, body: 'Only a plan that was never used can be deleted. Anything used is archived instead.', danger: true, confirmLabel: 'Delete' }))) return
        await api(`/platform/plans/${p.id}/`, { method: 'DELETE' })
      } else if (verb === 'migrate') {
        const others = (plans.data?.results ?? []).filter((x) => x.id !== p.id && x.is_active && x.lifecycle !== 'archived')
        const v = await ask({ title: `Move companies off ${p.name}`, body: 'You will see what changes before anything moves. No data is removed.', confirmLabel: 'Preview', fields: [{ name: 'to', label: 'Move them to', type: 'select', required: true, options: others.map((x) => [x.id, `${x.name} (${money(x.price, x.currency)})`] as [string, string]) }] })
        if (!v) return
        const pv = await api<{ to: string; blocked: number; tenants: { name: string; blockers: string[] }[]; old_price: string; new_price: string; old_currency: string; new_currency: string }>(`/platform/plans/${p.id}/migrate/`, { method: 'POST', json: { to_plan: v.to } })
        const lines = pv.tenants.map((t) => `${t.name}${t.blockers.length ? ': ' + t.blockers.join('; ') : ''}`).join('\n')
        if (pv.blocked) { toast(`${pv.blocked} companies have more than ${pv.to} allows. Nothing was moved.\n${lines}`, 'error'); return }
        if (!(await ask({ title: `Move ${pv.tenants.length} companies to ${pv.to}?`, body: `${money(pv.old_price, pv.old_currency)} → ${money(pv.new_price, pv.new_currency)}\n${lines}`, confirmLabel: 'Move companies', danger: true }))) return
        const r = await api<{ moved: number }>(`/platform/plans/${p.id}/migrate/`, { method: 'POST', json: { to_plan: v.to, confirm: true } })
        toast(`${r.moved} companies moved.`)
      } else await api(`/platform/plans/${p.id}/${verb}/`, { method: 'POST' })
      if (verb !== 'migrate') toast(verb === 'delete' ? 'Plan deleted.' : `Plan ${verb}d.`)
      qc.invalidateQueries({ queryKey: ['plans'] })
    } catch (e) { toast(errorText(e), 'error') }
  }
  const rows = (plans.data?.results ?? []).filter((p) => showArchived || p.lifecycle !== 'archived')
  return (
    <>
      <PageHeader title="Subscription plans" description="Plans describe limits and prices. Charging companies is not automated yet."
                  actions={<button type="button" className="btn-primary" onClick={() => setEditing('new')}><Plus size={16} />Add plan</button>} />
      <label className="check mb-3"><input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />Show archived plans</label>
      <Card flush>
        {plans.isError && <div className="p-4"><Alert tone="error">{errorText(plans.error)}</Alert></div>}
        <DataTable caption="Plans" rows={rows} loading={plans.isLoading} rowKey={(p) => p.id} empty={{ title: 'No plans yet', icon: <Layers size={20} /> }}
          columns={[
            { header: 'Plan', cell: (p) => <span><span className="font-semibold text-strong">{p.name}</span><span className="block text-xs text-muted">{p.code}</span></span> },
            { header: 'Price', cell: (p) => <>{money(p.price, p.currency)} <span className="text-xs text-muted">{words(p.billing_period)}</span></> },
            { header: 'Limits', cell: (p) => `${p.max_vehicles} vehicles · ${p.max_branches} branches · ${p.max_staff} staff` },
            { header: 'Trial', cell: (p) => `${p.trial_days} days` },
            { header: 'Status', cell: (p) => <Badge status={p.lifecycle ?? (p.is_active ? 'active' : 'inactive')} /> },
            { header: '', align: 'right', cell: (p) => (
              <span className="flex flex-wrap justify-end gap-2">
                {p.lifecycle !== 'archived' && <button type="button" className="btn-secondary btn-sm" onClick={() => setEditing(p)}>Edit</button>}
                <button type="button" className="btn-ghost btn-sm" onClick={() => setViewing(p)}>History</button>
                {p.lifecycle !== 'archived' && <button type="button" className="btn-ghost btn-sm" onClick={() => run(p, 'migrate')}>Move companies</button>}
                <button type="button" className="btn-ghost btn-sm" onClick={() => run(p, p.lifecycle === 'archived' ? 'restore' : 'archive')}>{p.lifecycle === 'archived' ? 'Restore' : 'Archive'}</button>
                <button type="button" className="btn-ghost btn-sm !text-red-600" onClick={() => run(p, 'delete')}>Delete</button>
              </span>
            ) },
          ]} />
      </Card>
      {viewing && <PlanDetailsModal plan={viewing} onClose={() => setViewing(null)} />}
      {editing && <PlanModal plan={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
    </>
  )
}

interface PlatformSettings { platform_name: string; whatsapp_number: string; contact_email: string; contact_phone: string; default_currency: string; maintenance_mode: boolean }

export function PlatformSettingsPage() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const q = useQuery({ queryKey: ['platform-settings'], queryFn: () => api<PlatformSettings>('/platform/settings/') })
  const f = useForm<PlatformSettings>({ values: { platform_name: q.data?.platform_name ?? '', whatsapp_number: q.data?.whatsapp_number ?? '', contact_email: q.data?.contact_email ?? '', contact_phone: q.data?.contact_phone ?? '', default_currency: q.data?.default_currency ?? '', maintenance_mode: q.data?.maintenance_mode ?? false } })
  const m = useMutation({
    mutationFn: (v: PlatformSettings) => api('/platform/settings/', { method: 'PATCH', json: v }),
    onSuccess: () => { toast('Settings saved.'); qc.invalidateQueries({ queryKey: ['platform-settings'] }); qc.invalidateQueries({ queryKey: ['public-platform'] }) },
    onError: (x) => toast(errorText(x), 'error'),
  })
  if (q.isLoading) return <Loader variant="page" />
  if (q.isError) return <Alert tone="error">{errorText(q.error)}</Alert>
  return (
    <div className="max-w-xl">
      <PageHeader title="Platform settings" description="Shown on the public website and in emails." />
      <Card>
        <form onSubmit={f.handleSubmit((v) => m.mutate(v))} className="grid gap-4">
          <Field label="Platform name" required {...f.register('platform_name')} />
          <Field label="Contact email" type="email" {...f.register('contact_email')} />
          <PhoneController control={f.control} name="contact_phone" label="Contact phone" />
        <PhoneController control={f.control} name="whatsapp_number" label="WhatsApp number" hint="Used for the chat button on the website." />
          <Field label="Currency for new companies" maxLength={3} required hint="Three letters, such as SLE or USD. Each company can change its own." {...f.register('default_currency')} />
          <label className="check"><input type="checkbox" {...f.register('maintenance_mode')} />Maintenance mode: only you can use the system until you turn this off</label>
          <button disabled={m.isPending} className="btn-primary">{m.isPending ? 'Saving…' : 'Save settings'}</button>
        </form>
      </Card>
    </div>
  )
}
