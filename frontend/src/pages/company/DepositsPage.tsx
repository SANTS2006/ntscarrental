import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, ShieldAlert, Upload } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { money, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, Field, PageHeader, Select } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'

interface Resv { id: string; reference: string; customer_name: string; vehicle_name: string; status: string }
interface Photo { id: string; stage: string; caption: string }
interface Damage { id: string; found_at: string; area: string; description: string; status: string; severity: string }
interface Comparison { handover: { mileage_km: number; fuel_level: number } | null; return: { mileage_km: number; fuel_level: number } | null; damage_records: Damage[]; photos: Photo[] }
interface Statement { currency: string; collected: string; deducted: string; refunded: string; balance: string; available: string; outstanding_charges: string; entries: { id: string; entry_type: string; amount: string; reason: string }[] }
interface Dispute { id: string; status: string; message: string; customer: string; reference: string; amount: string; reason: string }

function Case({ r }: { r: Resv }) {
  const { user } = useAuth()
  const canDeduct = !!user?.permissions.includes('deposits.manage')
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const [damage, setDamage] = useState('')
  const [evidence, setEvidence] = useState<string[]>([])
  const [toCharges, setToCharges] = useState(false)
  const [stage, setStage] = useState('return')
  const cmp = useQuery({ queryKey: ['cmp', r.id], queryFn: () => api<Comparison>(`/inspections/${r.id}/comparison/`) })
  const dep = useQuery({ queryKey: ['dep', r.id], queryFn: () => api<Statement>(`/deposits/${r.id}/`) })
  const refresh = (m: string) => { toast(m); qc.invalidateQueries({ queryKey: ['cmp', r.id] }); qc.invalidateQueries({ queryKey: ['dep', r.id] }) }
  const onError = (e: unknown) => toast(errorText(e), 'error')
  const upload = useMutation({
    mutationFn: (file: File) => { const fd = new FormData(); fd.append('file', file); fd.append('stage', stage); return api(`/inspections/${r.id}/photos/`, { method: 'POST', body: fd }) },
    onSuccess: () => refresh('Photo saved.'), onError,
  })
  const deduct = useMutation({
    mutationFn: () => api(`/deposits/${r.id}/deductions/`, { method: 'POST', json: { amount, reason, evidence, damage: damage || null, apply_to_charges: toCharges } }),
    onSuccess: () => { setAmount(''); setReason(''); setEvidence([]); setDamage(''); refresh('Deduction recorded and customer notified.') }, onError,
  })
  const release = useMutation({
    mutationFn: () => api(`/deposits/${r.id}/release/`, { method: 'POST', json: { amount: dep.data?.available, reason: 'Security deposit release' } }),
    onSuccess: () => refresh('Deposit refund requested. It must be approved and processed.'), onError,
  })
  const view = async (id: string) => {
    try { const x = await api<{ url: string }>(`/inspections/${r.id}/photos/${id}/url/`); window.open(x.url, '_blank', 'noopener,noreferrer') } catch (e) { onError(e) }
  }
  const c = cmp.data
  const d = dep.data
  const confirmDeduct = async () => {
    if (await ask({ title: `Deduct ${money(amount, d?.currency)} from the deposit?`, body: 'The customer is told and can dispute it.', danger: true, confirmLabel: 'Deduct' })) deduct.mutate()
  }
  const confirmRelease = async () => {
    if (await ask({ title: `Request a refund of ${money(d?.available, d?.currency)}?`, confirmLabel: 'Request refund' })) release.mutate()
  }
  const totals: [string, string | undefined][] = d ? [['Collected', d.collected], ['Deducted', d.deducted], ['Refunded', d.refunded], ['Balance', d.balance], ['Available', d.available], ['Outstanding charges', d.outstanding_charges]] : []
  return (
    <div className="space-y-5">
      <Card title={`${r.reference} · ${r.vehicle_name}`} description={r.customer_name} actions={<Badge status={r.status} />}>
        {d ? (
          <>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">{totals.map(([k, v]) => <div key={k} className="rounded-xl bg-mist p-3"><dt className="eyebrow">{k}</dt><dd className="tabular mt-1 font-semibold">{money(v, d.currency)}</dd></div>)}</dl>
            {!!d.entries.length && <ul className="mt-3 divide-y divide-line text-sm">{d.entries.map((e) => <li key={e.id} className="flex justify-between gap-3 py-2"><span><b>{words(e.entry_type)}</b> · {e.reason}</span><span className="tabular">{money(e.amount, d.currency)}</span></li>)}</ul>}
          </>
        ) : dep.isError && <Alert tone="error">{errorText(dep.error)}</Alert>}
      </Card>
      <Card title="Before and after">
        <p className="text-sm">Mileage: <b>{c?.handover?.mileage_km ?? '—'} → {c?.return?.mileage_km ?? '—'} km</b> · Fuel: <b>{c?.handover?.fuel_level ?? '—'}/8 → {c?.return?.fuel_level ?? '—'}/8</b></p>
        <ul className="mt-3 space-y-1.5 text-sm">{c?.damage_records.map((x) => <li key={x.id} className="flex flex-wrap items-center gap-2"><Badge tone={x.found_at === 'return' ? 'red' : 'grey'}>{x.found_at === 'return' ? 'New' : 'Existing'}</Badge>{x.area}: {x.description} <span className="text-muted">({words(x.status)})</span></li>)}</ul>
        <ul className="mt-3 divide-y divide-line text-sm">
          {c?.photos.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-2 py-2">
              <label className="check"><input type="checkbox" disabled={!canDeduct} checked={evidence.includes(p.id)} onChange={(e) => setEvidence(e.target.checked ? [...evidence, p.id] : evidence.filter((i) => i !== p.id))} />{words(p.stage)} photo {p.caption}{canDeduct && <span className="text-xs text-slate-400">(tick to use as evidence)</span>}</label>
              <button type="button" onClick={() => view(p.id)} className="btn-ghost btn-sm"><Eye size={14} />View</button>
            </li>
          ))}
        </ul>
        <div className="mt-3 flex flex-wrap items-end gap-3 border-t border-line pt-4">
          <Select label="Photo stage" value={stage} onChange={(e) => setStage(e.target.value)}><option value="handover">Handover</option><option value="return">Return</option></Select>
          <label className="btn-secondary cursor-pointer"><Upload size={15} />{upload.isPending ? 'Uploading…' : 'Add photo'}<input type="file" className="sr-only" accept="image/jpeg,image/png,image/webp" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = '' }} /></label>
        </div>
      </Card>
      {canDeduct && (
        <Card title="Deduct or release" description="A deduction needs a reason and evidence: a damage record or ticked photos.">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Deduction amount" inputMode="decimal" placeholder="50.00" value={amount} onChange={(e) => setAmount(e.target.value)} />
            <Field label="Reason" placeholder="Why is this deducted?" value={reason} onChange={(e) => setReason(e.target.value)} />
            <Select label="Damage record" value={damage} onChange={(e) => setDamage(e.target.value)}><option value="">None (use photos)</option>{c?.damage_records.filter((x) => x.found_at === 'return').map((x) => <option key={x.id} value={x.id}>{x.area}: {x.description}</option>)}</Select>
            <label className="check self-end pb-2"><input type="checkbox" checked={toCharges} onChange={(e) => setToCharges(e.target.checked)} />Use to settle return charges</label>
            <button type="button" className="btn-danger" disabled={!amount || !reason || deduct.isPending} onClick={confirmDeduct}>Deduct</button>
            <button type="button" className="btn-primary" disabled={!d || Number(d.available) <= 0 || release.isPending} onClick={confirmRelease}>Release remaining deposit</button>
          </div>
        </Card>
      )}
    </div>
  )
}

export function DepositsPage() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [term, setTerm] = useState('')
  const [picked, setPicked] = useState<Resv | null>(null)
  const found = useQuery({ queryKey: ['dep-search', term], enabled: term.length >= 3, queryFn: () => api<{ results: Resv[] }>(`/reservations/?q=${encodeURIComponent(term)}`) })
  const disputes = useQuery({ queryKey: ['disputes'], enabled: !!user?.permissions.includes('deposits.manage'), queryFn: () => api<Dispute[]>('/deposits/disputes/') })
  const resolve = useMutation({
    mutationFn: ({ d, uphold, resolution }: { d: Dispute; uphold: boolean; resolution: string }) => api(`/deposits/disputes/${d.id}/resolve/`, { method: 'POST', json: { uphold, resolution } }),
    onSuccess: () => { toast('Dispute resolved.'); qc.invalidateQueries({ queryKey: ['disputes'] }); qc.invalidateQueries({ queryKey: ['dep'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const settle = async (d: Dispute, uphold: boolean) => {
    const v = await ask({ title: `${uphold ? 'Uphold' : 'Reject'} the dispute on ${d.reference}?`, confirmLabel: uphold ? 'Uphold dispute' : 'Reject dispute', danger: !uphold, fields: [{ name: 'resolution', label: 'Reason for your decision', type: 'textarea', required: true }] })
    if (v) resolve.mutate({ d, uphold, resolution: v.resolution })
  }
  const open = disputes.data?.filter((d) => d.status === 'open') ?? []
  return (
    <div className="space-y-5">
      <PageHeader title="Deposits and damage" description="Compare handover and return, deduct with evidence and release what is left. Deposits are held money, not income." />
      {open.length > 0 && (
        <Card title={`Open disputes (${open.length})`} flush>
          <ul className="divide-y divide-line">
            {open.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm">
                <span><b>{d.reference}</b> · {d.customer} disputes {money(d.amount)} ({d.reason}): “{d.message}”</span>
                <span className="flex gap-2"><button type="button" className="btn-success btn-sm" onClick={() => settle(d, true)}>Uphold</button><button type="button" className="btn-secondary btn-sm" onClick={() => settle(d, false)}>Reject</button></span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card>
        <Field label="Find a reservation" placeholder="Reference, customer name or email" value={term} onChange={(e) => setTerm(e.target.value)} hint="Type at least three characters." />
        <ul className="mt-2 divide-y divide-line">{found.data?.results.slice(0, 8).map((r) => <li key={r.id}><button type="button" className="w-full py-2 text-left text-sm hover:opacity-70 transition" onClick={() => { setPicked(r); setTerm('') }}><b>{r.reference}</b> · {r.customer_name} · {r.vehicle_name}</button></li>)}</ul>
        {found.data?.results.length === 0 && <p className="mt-2 text-sm text-muted">No reservation matches.</p>}
      </Card>
      {picked ? <Case key={picked.id} r={picked} /> : <Card><Empty icon={<ShieldAlert size={20} />} title="Choose a reservation">Its deposit, damage records and photos appear here.</Empty></Card>}
    </div>
  )
}
