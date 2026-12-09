// Branches, staff and role permissions.
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, Check, Plus, UserPlus, Users } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth, type User } from '../../lib/auth'
import { initials, ROLE_LABELS } from '../../ui/format'
import { Alert, Badge, Card, Field, PageHeader, Pager, SearchBox, Select, Tabs } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { useSlice } from '../../ui/lists'
import { DataTable } from '../../ui/table'
import { StaffRoles, type HeldRole } from './StaffRoles'
import { PhoneController } from '../../ui/PhoneField'

interface Branch { id: string; name: string; code: string; city: string; country: string; address?: string; phone?: string; is_active: boolean; manager: string | null; manager_name: string | null; staff_count: number }
interface Staff { id: string; email: string; full_name: string; phone: string; role: string; branch: string | null; branch_name: string | null; is_active: boolean; must_change_password: boolean; employment_id: string; employment_date: string | null; extra_permissions: string[]; other_roles: HeldRole[] }

interface RoleTable { permissions: Record<string, string>; role_defaults: Record<string, string[]> }
const useRoleTable = () => useQuery({ queryKey: ['staff-roles'], queryFn: () => api<RoleTable>('/staff/roles/'), staleTime: Infinity })

type StaffAction = 'deactivate' | 'reactivate' | 'reset-password' | 'reset-two-factor'
const COMPANY_WIDE = new Set(['company_admin', 'accountant'])
const STAFF_ROLES = ['company_admin', 'branch_manager', 'rental_agent', 'cashier', 'fleet_officer', 'accountant', 'mechanic']
const MANAGEABLE_BY_BRANCH = ['rental_agent', 'cashier', 'fleet_officer', 'mechanic']

const branchSchema = z.object({
  name: z.string().min(2, 'Enter the branch name'), code: z.string().min(1, 'Enter a short code').max(20),
  city: z.string().min(2, 'Enter the city'), country: z.string().length(2, '2-letter code, e.g. SL'),
  address: z.string().optional(), phone: z.string().optional(),
})
type BranchValues = z.infer<typeof branchSchema>

function BranchForm({ branch, onClose }: { branch: Branch | null; onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const f = useForm<BranchValues>({
    resolver: zodResolver(branchSchema),
    defaultValues: branch ? { name: branch.name, code: branch.code, city: branch.city, country: branch.country, address: branch.address ?? '', phone: branch.phone ?? '' } : undefined,
  })
  const e = f.formState.errors
  const save = useMutation({
    mutationFn: (v: BranchValues) => api(branch ? `/branches/${branch.id}/` : '/branches/', { method: branch ? 'PATCH' : 'POST', json: v }),
    onSuccess: () => { toast(branch ? 'Branch updated.' : 'Branch created.'); qc.invalidateQueries({ queryKey: ['branches'] }); onClose() },
    onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal title={branch ? `Edit ${branch.name}` : 'Add a branch'} onClose={onClose}>
      <form noValidate onSubmit={f.handleSubmit((v) => save.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Branch name" required placeholder="e.g. Freetown Airport" error={e.name?.message} {...f.register('name')} />
        <Field label="Code" required placeholder="e.g. FTA" error={e.code?.message} {...f.register('code')} />
        <Field label="City" placeholder="e.g. Freetown" required error={e.city?.message} {...f.register('city')} />
        <Field label="Country code" required maxLength={2} placeholder="SL" error={e.country?.message} {...f.register('country')} />
        <Field label="Address" placeholder="Street, area and town" {...f.register('address')} />
        <PhoneController control={f.control} name="phone" label="Phone" />
        <div className="flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : branch ? 'Save branch' : 'Create branch'}</button>
        </div>
      </form>
    </Modal>
  )
}

export function BranchesPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'company_admin'
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [editing, setEditing] = useState<Branch | 'new' | null>(null)
  const branches = useQuery({ queryKey: ['branches'], queryFn: () => fetchAll<Branch>('/branches/') })
  const managers = useQuery({ queryKey: ['staff', 'managers'], enabled: isAdmin, queryFn: () => fetchAll<Staff>('/staff/?is_active=true') })
  const refresh = () => qc.invalidateQueries({ queryKey: ['branches'] })
  const onError = (x: unknown) => toast(errorText(x), 'error')
  const toggle = useMutation({
    mutationFn: (b: Branch) => api(`/branches/${b.id}/`, { method: 'PATCH', json: { is_active: !b.is_active } }),
    onSuccess: () => { toast('Branch updated.'); refresh() }, onError,
  })
  const assign = useMutation({
    mutationFn: ({ id, user }: { id: string; user: string }) => api(`/branches/${id}/assign-manager/`, { method: 'POST', json: { user } }),
    onSuccess: () => { toast('Manager assigned.'); refresh(); qc.invalidateQueries({ queryKey: ['staff'] }) }, onError,
  })
  const askToggle = async (b: Branch) => {
    if (await ask({ title: `${b.is_active ? 'Deactivate' : 'Activate'} ${b.name}?`, danger: b.is_active, confirmLabel: b.is_active ? 'Deactivate' : 'Activate' })) toggle.mutate(b)
  }
  return (
    <>
      <PageHeader title="Branches" description="Your locations, who manages them and how many people work there."
                  actions={isAdmin && <button type="button" className="btn-primary" onClick={() => setEditing('new')}><Plus size={16} />Add branch</button>} />
      <Card flush>
        <DataTable caption="Branches" rows={branches.data?.results} loading={branches.isLoading} rowKey={(b) => b.id} empty={{ title: 'No branches yet', icon: <Building2 size={20} /> }}
          columns={[
            { header: 'Branch', cell: (b) => <span><span className="font-semibold text-strong">{b.name}</span><span className="block text-xs text-muted">{b.code}</span></span> },
            { header: 'City', cell: (b) => b.city },
            { header: 'Manager', cell: (b) => isAdmin ? (
              <select aria-label={`Manager for ${b.name}`} className="input !mt-0 !w-48 !py-1.5" value={b.manager ?? ''} onChange={(ev) => ev.target.value && assign.mutate({ id: b.id, user: ev.target.value })}>
                <option value={b.manager ?? ''}>{b.manager_name ?? 'Unassigned'}</option>
                {managers.data?.results.filter((m) => m.id !== b.manager && [m.role, ...m.other_roles.map((r) => r.role)].includes('branch_manager')).map((m) => <option key={m.id} value={m.id}>{m.full_name}</option>)}
              </select>
            ) : (b.manager_name ?? '—') },
            { header: 'Staff', cell: (b) => b.staff_count },
            { header: 'Status', cell: (b) => <Badge status={b.is_active ? 'active' : 'inactive'} /> },
            { header: '', align: 'right', cell: (b) => isAdmin && (
              <span className="flex justify-end gap-2">
                <button type="button" className="btn-secondary btn-sm" onClick={() => setEditing(b)}>Edit</button>
                <button type="button" className="btn-ghost btn-sm" onClick={() => askToggle(b)}>{b.is_active ? 'Deactivate' : 'Activate'}</button>
              </span>
            ) },
          ]} />
      </Card>
      {editing && <BranchForm branch={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
    </>
  )
}

const staffSchema = z.object({
  full_name: z.string().min(2, 'Enter the full name'), email: z.string().email('Enter a valid email'),
  phone: z.string().min(7, 'Enter a phone number'), role: z.string().min(1, 'Choose a role'),
  branch: z.string().optional(), employment_id: z.string().optional(), employment_date: z.string().optional(),
})
type StaffValues = z.infer<typeof staffSchema>

function StaffForm({ member, me, onClose }: { member: Staff | null; me: User; onClose: () => void }) {
  const isAdmin = me.role === 'company_admin'
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const branches = useQuery({ queryKey: ['branches'], queryFn: () => fetchAll<Branch>('/branches/') })
  const f = useForm<StaffValues>({
    resolver: zodResolver(staffSchema),
    defaultValues: member
      ? { full_name: member.full_name, email: member.email, phone: member.phone ?? '', role: member.role, branch: member.branch ?? '', employment_id: member.employment_id ?? '', employment_date: member.employment_date ?? '' }
      : { role: '', branch: '' },
    values: undefined,
  })
  const [extra, setExtra] = useState<string[]>(member?.extra_permissions ?? [])
  const e = f.formState.errors
  const role = f.watch('role') ?? ''
  // With several roles, role, branch and extras are changed per role under "Roles".
  const several = !!member?.other_roles.length
  const roles = isAdmin ? STAFF_ROLES : MANAGEABLE_BY_BRANCH
  const save = useMutation({
    mutationFn: (v: StaffValues) => {
      const { email, role: chosenRole, branch, ...rest } = v
      const access = several ? {} : { role: chosenRole, branch: COMPANY_WIDE.has(chosenRole) ? null : (branch || null), ...(isAdmin ? { extra_permissions: extra } : {}) }
      const body = { ...rest, ...access, employment_date: v.employment_date || null }
      return member
        ? api(`/staff/${member.id}/`, { method: 'PATCH', json: body }) // email changes only through the person's own verified flow
        : api('/staff/', { method: 'POST', json: { ...body, email } })
    },
    onSuccess: () => {
      toast(member ? 'Staff member updated.' : 'Staff member created and invitation emailed.')
      qc.invalidateQueries({ queryKey: ['staff'] }); qc.invalidateQueries({ queryKey: ['branches'] })
      onClose()
    },
    onError: (x) => toast(errorText(x), 'error'),
  })
  const table = useRoleTable().data
  const defaults = table?.role_defaults[role] ?? []
  return (
    <Modal wide title={member ? `Edit ${member.full_name}` : 'Add a staff member'} description={member ? member.email : 'They receive a temporary password by email.'} onClose={onClose}>
      <form noValidate onSubmit={f.handleSubmit((v) => save.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Full name" placeholder="e.g. Aminata Kamara" required error={e.full_name?.message} {...f.register('full_name')} />
        <Field label="Email" type="email" required disabled={!!member} error={e.email?.message} {...f.register('email')} />
        <PhoneController control={f.control} name="phone" label="Phone" required />
        {several && <p className="text-sm text-muted sm:col-span-2">This person has more than one role. Change them with the Roles button.</p>}
        {!several && <Select label="Role" required error={e.role?.message} {...f.register('role')}><option value="">Select a role</option>{roles.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}</Select>}
        {!several && isAdmin && !COMPANY_WIDE.has(role) && (
          <Select label="Branch" required {...f.register('branch')}><option value="">Select a branch</option>{branches.data?.results.filter((b) => b.is_active).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select>
        )}
        <Field label="Employment ID" placeholder="e.g. EMP-001" {...f.register('employment_id')} />
        <Field label="Employment date" type="date" {...f.register('employment_date')} />
        {!several && isAdmin && role && role !== 'company_admin' && (
          <fieldset className="sm:col-span-2">
            <legend className="label">Extra permissions</legend>
            <p className="mb-2 text-xs text-muted">Greyed ticks already come with the role.</p>
            <div className="grid gap-2 rounded-xl border border-line p-3 sm:grid-cols-2">
              {Object.entries(table?.permissions ?? {}).map(([code, label]) => (
                <label key={code} className="check">
                  <input type="checkbox" disabled={defaults.includes(code)} checked={defaults.includes(code) || extra.includes(code)}
                         onChange={(ev) => setExtra(ev.target.checked ? [...extra, code] : extra.filter((x) => x !== code))} />
                  <span className={defaults.includes(code) ? 'text-slate-400' : ''}>{label}</span>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : member ? 'Save changes' : 'Create and send invitation'}</button>
        </div>
      </form>
    </Modal>
  )
}

function RoleMatrix() {
  const roles = STAFF_ROLES.filter((r) => r !== 'company_admin')
  const q = useRoleTable()
  if (q.isError) return <Alert tone="error">{errorText(q.error)}</Alert>
  return (
    <Card title="What each role can do" description="Defaults for reference. A company administrator holds every permission, and can grant more to individuals. The server enforces all of them." flush>
      <div className="overflow-x-auto">
        <table className="table">
          <thead><tr><th scope="col">Permission</th>{roles.map((r) => <th key={r} scope="col" className="!text-center">{ROLE_LABELS[r]}</th>)}</tr></thead>
          <tbody>
            {Object.entries(q.data?.permissions ?? {}).map(([code, label]) => (
              <tr key={code}>
                <th scope="row" className="!border-b !bg-transparent !px-4 !py-3 !text-sm !font-medium !normal-case !tracking-normal !text-ink-900">{label}</th>
                {roles.map((r) => <td key={r} className="text-center">{q.data?.role_defaults[r]?.includes(code) ? <Check size={16} className="mx-auto text-emerald-600" aria-label="Yes" /> : <span aria-label="No" className="text-slate-300">–</span>}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

export function StaffPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'company_admin'
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [tab, setTab] = useState<'people' | 'roles'>('people')
  const [editing, setEditing] = useState<Staff | 'new' | null>(null)
  const [term, setTerm] = useState('')
  const [role, setRole] = useState('')
  const [rolesOf, setRolesOf] = useState<Staff | null>(null)
  const table = useRoleTable().data
  const branches = useQuery({ queryKey: ['branches'], queryFn: () => fetchAll<Branch>('/branches/') })
  const staff = useQuery({ queryKey: ['staff'], queryFn: () => fetchAll<Staff>('/staff/') })
  const needle = term.toLowerCase()
  const filtered = staff.data?.results.filter((s) => (!role || s.role === role || s.other_roles.some((r) => r.role === role)) && `${s.full_name} ${s.email} ${s.employment_id}`.toLowerCase().includes(needle))
  const list = useSlice(filtered, `${term}|${role}`)
  const act = useMutation({
    mutationFn: ({ s, a }: { s: Staff; a: StaffAction }) => api(`/staff/${s.id}/${a}/`, { method: 'POST' }),
    onSuccess: (_d, v) => { toast(v.a === 'reset-password' ? 'New temporary password emailed.' : 'Updated.'); qc.invalidateQueries({ queryKey: ['staff'] }); qc.invalidateQueries({ queryKey: ['branches'] }) },
    onError: (x) => toast(errorText(x), 'error'),
  })
  const confirmAct = async (s: Staff, a: StaffAction) => {
    const [title, confirmLabel] = {
      'reset-password': [`Email ${s.full_name} a new temporary password?`, 'Send password'],
      'reset-two-factor': [`Turn off two-factor sign-in for ${s.full_name}? Only if they lost their phone and backup codes.`, 'Turn off'],
      deactivate: [`Deactivate ${s.full_name}?`, 'Deactivate'],
      reactivate: [`Reactivate ${s.full_name}?`, 'Reactivate'],
    }[a]
    if (await ask({ title, danger: a === 'deactivate' || a === 'reset-two-factor', confirmLabel })) act.mutate({ s, a })
  }
  const canManage = (s: Staff) => s.id !== user?.id && (isAdmin || (MANAGEABLE_BY_BRANCH.includes(s.role) && !s.other_roles.length))
  return (
    <>
      <PageHeader title="Staff and roles" actions={<button type="button" className="btn-primary" onClick={() => setEditing('new')}><UserPlus size={16} />Add staff</button>} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Tabs label="Staff sections" value={tab} onChange={setTab} items={[{ value: 'people', label: 'People', count: staff.data?.results.length }, { value: 'roles', label: 'Roles and permissions' }]} />
        {tab === 'people' && <>
          <SearchBox label="Search staff" placeholder="Search name, email or ID" value={term} onChange={setTerm} />
          <select aria-label="Filter by role" className="input !mt-0 !w-auto" value={role} onChange={(e) => setRole(e.target.value)}><option value="">All roles</option>{STAFF_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}</select>
        </>}
      </div>
      {tab === 'roles' ? <RoleMatrix /> : (
        <Card flush>
          <DataTable caption="Staff" rows={list.rows} loading={staff.isLoading} rowKey={(s) => s.id} empty={{ title: 'No staff found', icon: <Users size={20} /> }}
            columns={[
              { header: 'Name', cell: (s) => (
                <span className="flex items-center gap-3 text-left">
                  <span className="grid size-9 shrink-0 place-items-center rounded-full bg-contrast text-xs font-bold text-on-contrast">{initials(s.full_name)}</span>
                  <span><span className="block font-semibold text-strong">{s.full_name}</span><span className="block text-xs text-muted">{s.email}</span></span>
                </span>
              ) },
              { header: 'Role', cell: (s) => (
                <span>{ROLE_LABELS[s.role] ?? s.role}
                  {s.other_roles.length > 0 && <span className="block text-xs text-muted">Also: {s.other_roles.map((r) => ROLE_LABELS[r.role] ?? r.role).join(', ')}</span>}
                </span>
              ) },
              { header: 'Branch', cell: (s) => s.branch_name ?? 'All branches' },
              { header: 'Status', cell: (s) => <Badge status={s.is_active ? (s.must_change_password ? 'invited' : 'active') : 'inactive'} /> },
              { header: '', align: 'right', cell: (s) => (
                <span className="flex flex-wrap justify-end gap-1.5">
                  {isAdmin && <button type="button" className="btn-secondary btn-sm" onClick={() => setRolesOf(s)}>Roles</button>}
                  {canManage(s) && <>
                  <button type="button" className="btn-secondary btn-sm" onClick={() => setEditing(s)}>Edit</button>
                  <button type="button" className="btn-ghost btn-sm" onClick={() => confirmAct(s, 'reset-password')}>Reset password</button>
                  {isAdmin && <button type="button" className="btn-ghost btn-sm" onClick={() => confirmAct(s, 'reset-two-factor')}>Reset two-factor</button>}
                  <button type="button" className="btn-ghost btn-sm" onClick={() => confirmAct(s, s.is_active ? 'deactivate' : 'reactivate')}>{s.is_active ? 'Deactivate' : 'Reactivate'}</button>
                  </>}
                </span>
              ) },
            ]} />
          <Pager page={list.page} total={list.total} size={list.size} onPage={list.setPage} />
        </Card>
      )}
      {editing && user && <StaffForm member={editing === 'new' ? null : editing} me={user} onClose={() => setEditing(null)} />}
      {rolesOf && <StaffRoles member={rolesOf} roles={STAFF_ROLES} companyWide={COMPANY_WIDE} table={table} branches={branches.data?.results ?? []} onClose={() => setRolesOf(null)} />}
    </>
  )
}
