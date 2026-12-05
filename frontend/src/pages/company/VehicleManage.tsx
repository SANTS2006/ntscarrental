// Photos, availability blocks and branch transfer for one vehicle.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Star, Trash2, Upload } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { dateTime, words } from '../../ui/format'
import { Badge, Empty, Field, Select, Tabs } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import type { Named } from '../shared/types'
import type { Vehicle } from './VehicleForm'

interface Block { id: string; start_at: string; end_at: string; kind: string; note: string }

function useVehicleAction(onDone?: () => void) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  return useMutation({
    mutationFn: ({ path, method = 'POST', json, body }: { path: string; method?: string; json?: unknown; body?: FormData; message: string }) => api(path, { method, json, body }),
    onSuccess: (_d, v) => { toast(v.message); qc.invalidateQueries({ queryKey: ['vehicles'] }); qc.invalidateQueries({ queryKey: ['blocks'] }); onDone?.() },
    onError: (e) => toast(errorText(e), 'error'),
  })
}

function Photos({ vehicle, canManage }: { vehicle: Vehicle; canManage: boolean }) {
  const [kind, setKind] = useState('exterior')
  const { ask } = useFeedback()
  const act = useVehicleAction()
  const upload = (file: File) => {
    const body = new FormData()
    body.append('file', file)
    body.append('kind', kind)
    act.mutate({ path: `/vehicles/${vehicle.id}/images/`, body, message: 'Photo uploaded.' })
  }
  const remove = async (id: string) => {
    if (await ask({ title: 'Delete this photo?', danger: true, confirmLabel: 'Delete photo' })) act.mutate({ path: `/vehicles/${vehicle.id}/images/${id}/`, method: 'DELETE', message: 'Photo deleted.' })
  }
  return (
    <div className="space-y-4">
      {vehicle.images.length === 0 ? <Empty title="No photos yet" /> : (
        <ul className="grid gap-3 sm:grid-cols-3">
          {vehicle.images.map((img) => (
            <li key={img.id} className="overflow-hidden rounded-xl border border-line">
              <img src={img.url} alt={`${vehicle.name}, ${img.kind}`} className="aspect-[4/3] w-full object-cover" />
              <div className="flex items-center justify-between gap-1 p-2 text-xs">
                {img.is_primary ? <Badge tone="green">Cover</Badge> : <span className="text-muted">{words(img.kind)}</span>}
                {canManage && (
                  <span className="flex gap-1">
                    {!img.is_primary && <button type="button" className="btn-ghost btn-sm" aria-label="Use as cover photo" title="Use as cover" onClick={() => act.mutate({ path: `/vehicles/${vehicle.id}/images/${img.id}/primary/`, message: 'Cover photo changed.' })}><Star size={14} /></button>}
                    <button type="button" className="btn-ghost btn-sm" aria-label="Delete photo" title="Delete" onClick={() => remove(img.id)}><Trash2 size={14} /></button>
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {canManage && (
        <div className="flex flex-wrap items-end gap-3 border-t border-line pt-4">
          <Select label="Photo type" value={kind} onChange={(e) => setKind(e.target.value)}><option value="exterior">Exterior</option><option value="interior">Interior</option><option value="other">Other</option></Select>
          <label className="btn-primary cursor-pointer"><Upload size={15} />{act.isPending ? 'Uploading…' : 'Upload photo'}
            <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" disabled={act.isPending}
                   onChange={(e) => { const file = e.target.files?.[0]; if (file) upload(file); e.target.value = '' }} />
          </label>
        </div>
      )}
    </div>
  )
}

function Blocks({ vehicle, canManage }: { vehicle: Vehicle; canManage: boolean }) {
  const [form, setForm] = useState({ start_at: '', end_at: '', kind: 'maintenance', note: '' })
  const blocks = useQuery({ queryKey: ['blocks', vehicle.id], queryFn: () => api<Block[]>(`/vehicles/${vehicle.id}/blocks/`) })
  const act = useVehicleAction()
  const { ask } = useFeedback()
  const release = async (b: Block) => {
    if (await ask({ title: 'Release this block?', body: 'The vehicle becomes bookable for those dates again.', confirmLabel: 'Release' })) act.mutate({ path: `/vehicles/${vehicle.id}/blocks/${b.id}/release/`, message: 'Block released.' })
  }
  return (
    <div className="space-y-4">
      {blocks.data?.length === 0 ? <Empty title="No dates are blocked" /> : (
        <ul className="divide-y divide-line">
          {blocks.data?.map((b) => (
            <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
              <span><b>{words(b.kind)}</b> · {dateTime(b.start_at)} – {dateTime(b.end_at)}{b.note && <span className="block text-muted">{b.note}</span>}</span>
              {canManage && ['maintenance', 'other'].includes(b.kind) && <button type="button" className="btn-secondary btn-sm" onClick={() => release(b)}>Release</button>}
            </li>
          ))}
        </ul>
      )}
      {canManage && (
        <form className="grid gap-3 border-t border-line pt-4 sm:grid-cols-2"
              onSubmit={(e) => { e.preventDefault(); act.mutate({ path: `/vehicles/${vehicle.id}/blocks/`, json: form, message: 'Dates blocked.' }) }}>
          <Field label="From" type="datetime-local" required value={form.start_at} onChange={(e) => setForm({ ...form, start_at: e.target.value })} />
          <Field label="Until" type="datetime-local" required value={form.end_at} onChange={(e) => setForm({ ...form, end_at: e.target.value })} />
          <Select label="Reason" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="maintenance">Maintenance</option><option value="other">Other restriction</option></Select>
          <Field label="Note" placeholder="Add a short note" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
          <button className="btn-primary sm:col-span-2" disabled={act.isPending}>Block these dates</button>
        </form>
      )}
    </div>
  )
}

function Transfer({ vehicle, onDone }: { vehicle: Vehicle; onDone: () => void }) {
  const [to, setTo] = useState('')
  const [note, setNote] = useState('')
  const branches = useQuery({ queryKey: ['branches'], queryFn: () => fetchAll<Named>('/branches/') })
  const act = useVehicleAction(onDone)
  return (
    <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: `/vehicles/${vehicle.id}/transfer/`, json: { to_branch: to, note }, message: 'Vehicle transferred.' }) }}>
      <p className="text-sm text-muted">Currently at {vehicle.branch_name}.</p>
      <Select label="Move to" required value={to} onChange={(e) => setTo(e.target.value)}>
        <option value="">Select a branch</option>{branches.data?.results.filter((b) => b.id !== vehicle.branch).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
      </Select>
      <Field label="Note" placeholder="Add a short note" value={note} onChange={(e) => setNote(e.target.value)} />
      <button className="btn-primary" disabled={!to || act.isPending}>Transfer vehicle</button>
    </form>
  )
}

export function VehicleManage({ vehicle, onClose }: { vehicle: Vehicle; onClose: () => void }) {
  const { user } = useAuth()
  const canManage = !!user?.permissions.includes('vehicles.manage')
  const companyWide = ['company_admin', 'accountant'].includes(user?.role ?? '')
  const [tab, setTab] = useState<'photos' | 'blocks' | 'transfer'>('photos')
  return (
    <Modal wide title={vehicle.name} description={`${vehicle.registration_number} · ${vehicle.branch_name}`} onClose={onClose}>
      <div className="mb-4">
        <Tabs label="Vehicle sections" value={tab} onChange={setTab} items={[
          { value: 'photos' as const, label: 'Photos', count: vehicle.images.length }, { value: 'blocks' as const, label: 'Blocked dates' },
          ...(canManage && companyWide ? [{ value: 'transfer' as const, label: 'Transfer' }] : []),
        ]} />
      </div>
      {tab === 'photos' && <Photos vehicle={vehicle} canManage={canManage} />}
      {tab === 'blocks' && <Blocks vehicle={vehicle} canManage={canManage} />}
      {tab === 'transfer' && <Transfer vehicle={vehicle} onDone={onClose} />}
    </Modal>
  )
}
