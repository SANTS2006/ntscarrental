import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Car, Plus, Tags } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { VehiclePhoto } from '../../ui/art'
import { money, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, Field, PageHeader, Pager, SearchBox } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'
import { useSlice } from '../../ui/lists'
import type { Named } from '../shared/types'
import { VehicleForm, type Vehicle } from './VehicleForm'
import { VehicleManage } from './VehicleManage'

const MANUAL_STATUSES = ['available', 'maintenance', 'damaged', 'inactive', 'awaiting_inspection']
const ALL_STATUSES = ['available', 'reserved', 'pending_confirmation', 'rented', 'maintenance', 'damaged', 'inactive', 'awaiting_inspection']

function Categories({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [name, setName] = useState('')
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => fetchAll<Named>('/vehicle-categories/') })
  const add = useMutation({
    mutationFn: () => api('/vehicle-categories/', { method: 'POST', json: { name } }),
    onSuccess: () => { setName(''); toast('Category added.'); qc.invalidateQueries({ queryKey: ['categories'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Modal title="Vehicle categories" description="Customers filter your fleet by these." onClose={onClose}>
      <ul className="mb-4 flex flex-wrap gap-2">{categories.data?.results.map((c) => <li key={c.id} className="rounded-full bg-mist px-3 py-1.5 text-sm font-medium">{c.name}</li>)}</ul>
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); add.mutate() }}>
        <Field className="flex-1" label="New category" placeholder="e.g. SUV" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn-primary" disabled={!name.trim() || add.isPending}>Add</button>
      </form>
    </Modal>
  )
}

export function VehiclesPage() {
  const { user } = useAuth()
  const canManage = user?.permissions.includes('vehicles.manage') ?? false
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [editing, setEditing] = useState<Vehicle | 'new' | null>(null)
  const [managingId, setManagingId] = useState('')
  const [categoriesOpen, setCategoriesOpen] = useState(false)
  const [term, setTerm] = useState('')
  const [status, setStatus] = useState('')
  const [category, setCategory] = useState('')
  const [branch, setBranch] = useState('')
  const vehicles = useQuery({ queryKey: ['vehicles'], queryFn: () => fetchAll<Vehicle>('/vehicles/') })
  const rows = vehicles.data?.results
  const needle = term.toLowerCase()
  const filtered = rows?.filter((v) => (!status || v.status === status) && (!category || v.category_name === category) && (!branch || v.branch_name === branch)
    && `${v.name} ${v.registration_number} ${v.manufacturer} ${v.model}`.toLowerCase().includes(needle))
  const list = useSlice(filtered, `${term}|${status}|${category}|${branch}`, 12)
  const unique = (key: 'category_name' | 'branch_name') => [...new Set(rows?.map((v) => v[key]))].sort()
  const managing = rows?.find((v) => v.id === managingId)
  const refresh = () => qc.invalidateQueries({ queryKey: ['vehicles'] })
  const changeStatus = useMutation({
    mutationFn: ({ id, status: next }: { id: string; status: string }) => api(`/vehicles/${id}/set-status/`, { method: 'POST', json: { status: next } }),
    onSuccess: () => { toast('Status updated.'); refresh() }, onError: (x) => toast(errorText(x), 'error'),
  })
  const select = (label: string, value: string, onChange: (v: string) => void, all: string, options: string[]) => (
    <select aria-label={label} className="input !mt-0 !w-auto" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{all}</option>{options.map((o) => <option key={o} value={o}>{words(o)}</option>)}
    </select>
  )
  return (
    <>
      <PageHeader title="Vehicles" description={rows ? `${rows.length} in your fleet.` : undefined}
                  actions={canManage && <>
                    <button type="button" className="btn-secondary" onClick={() => setCategoriesOpen(true)}><Tags size={16} />Categories</button>
                    <button type="button" className="btn-primary" onClick={() => setEditing('new')}><Plus size={16} />Add vehicle</button>
                  </>} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Search vehicles" placeholder="Name, plate or model" value={term} onChange={setTerm} />
        {select('Filter by status', status, setStatus, 'All statuses', ALL_STATUSES)}
        {select('Filter by category', category, setCategory, 'All categories', unique('category_name'))}
        {select('Filter by branch', branch, setBranch, 'All branches', unique('branch_name'))}
      </div>
      {vehicles.isError && <Alert tone="error">{errorText(vehicles.error)}</Alert>}
      {vehicles.isLoading ? <Loader variant="page" /> : list.total === 0 ? <Card><Empty icon={<Car size={20} />} title={rows?.length ? 'No vehicles match' : 'No vehicles yet'} /></Card> : (
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {list.rows?.map((v) => (
            <li key={v.id} className="card flex flex-col overflow-hidden">
              <div className="relative aspect-[16/9] bg-mist">
                <VehiclePhoto src={(v.images.find((i) => i.is_primary) ?? v.images[0])?.url} alt={v.name} className="size-full object-cover" />
                <span className="absolute left-3 top-3"><Badge status={v.status} /></span>
              </div>
              <div className="flex flex-1 flex-col p-4">
                <h2 className="truncate font-bold text-strong">{v.name}</h2>
                <p className="truncate text-sm text-muted">{v.registration_number} · {v.category_name} · {v.branch_name}</p>
                <p className="mt-2 text-sm"><b className="tabular text-base">{money(v.daily_rate)}</b> / day · deposit {money(v.security_deposit)}</p>
                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
                  <button type="button" className="btn-secondary btn-sm" onClick={() => setManagingId(v.id)}>{canManage ? 'Photos and dates' : 'View'}</button>
                  {canManage && <>
                    <button type="button" className="btn-ghost btn-sm" onClick={() => setEditing(v)}>Edit</button>
                    <select aria-label={`Status of ${v.name}`} className="input !ml-auto !mt-0 !w-36 !py-1.5 !text-xs" value={MANUAL_STATUSES.includes(v.status) ? v.status : ''}
                            onChange={(e) => e.target.value && changeStatus.mutate({ id: v.id, status: e.target.value })}>
                      {!MANUAL_STATUSES.includes(v.status) && <option value="">{words(v.status)}</option>}
                      {MANUAL_STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}
                    </select>
                  </>}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      <Pager page={list.page} total={list.total} size={list.size} onPage={list.setPage} />
      {editing && <VehicleForm key={editing === 'new' ? 'new' : editing.id} vehicle={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
                               onSaved={(m) => { setEditing(null); toast(m); refresh() }} />}
      {managing && <VehicleManage vehicle={managing} onClose={() => setManagingId('')} />}
      {categoriesOpen && <Categories onClose={() => setCategoriesOpen(false)} />}
    </>
  )
}
