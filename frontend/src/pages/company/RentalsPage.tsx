// Handover, return and inspection of vehicles.
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, PenLine } from 'lucide-react'
import { api, downloadFile, errorText } from '../../lib/api'
import { dateTime, money, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, Field, PageHeader, SearchBox, Select, Tabs, TextArea } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'

export interface BoardRow { id: string; reference: string; customer: string; phone: string; vehicle: string; mileage_km: number; start_at: string; end_at: string; rental_due: string; deposit_due: string; currency: string; agreement: { id: string; status: string } | null }
export interface Board { collections: BoardRow[]; active: BoardRow[]; inspections: BoardRow[] }
type Mode = 'handover' | 'return' | 'inspect'

const lines = (text: string) => (text ?? '').split('\n').map((l) => l.trim()).filter(Boolean)
/** "Area: description" per line. */
const damage = (text: string) => lines(text).map((l) => { const [area, ...rest] = l.split(':'); return { area: area.trim(), description: rest.join(':').trim() || area.trim() } })

interface HandoverForm { identity_verified: boolean; licence_verified: boolean; mileage_km: number; fuel_level: number; damage: string; accessories: string; notes: string; customer_ack_name: string }
interface ReturnForm { mileage_km: number; fuel_level: number; exterior_notes: string; interior_notes: string; damage: string; charge_label: string; charge_amount: string }
interface PanelProps { row: BoardRow; done: (message: string) => void }

const fuelOptions = Array.from({ length: 9 }, (_, i) => <option key={i} value={i}>{i}/8</option>)

function HandoverPanel({ row, done }: PanelProps) {
  const f = useForm<HandoverForm>({ defaultValues: { mileage_km: row.mileage_km, fuel_level: 8 } })
  const [err, setErr] = useState('')
  const m = useMutation({
    mutationFn: ({ damage: d, accessories, ...v }: HandoverForm) => api(`/handovers/${row.id}/`, { method: 'POST', json: { ...v, mileage_km: Number(v.mileage_km), fuel_level: Number(v.fuel_level), existing_damage: damage(d), accessories: lines(accessories) } }),
    onSuccess: () => done(`${row.reference} handed over.`), onError: (x) => setErr(errorText(x)),
  })
  const e = f.formState.errors
  return (
    <form noValidate onSubmit={f.handleSubmit((v) => { setErr(''); m.mutate(v) })} className="grid gap-4 sm:grid-cols-2">
      <label className="check rounded-xl border border-line p-3"><input type="checkbox" {...f.register('identity_verified')} />Customer identity verified</label>
      <label className="check rounded-xl border border-line p-3"><input type="checkbox" {...f.register('licence_verified')} />Driving licence verified</label>
      <Field label="Mileage (km)" type="number" required error={e.mileage_km && 'Enter the mileage'} {...f.register('mileage_km', { required: true })} />
      <Select label="Fuel level" required {...f.register('fuel_level')}>{fuelOptions}</Select>
      <TextArea label="Existing damage" placeholder="Rear bumper: small scratch" hint='One per line, "Area: description"' rows={3} {...f.register('damage')} />
      <TextArea label="Accessories" placeholder="Spare wheel" hint="One per line" rows={3} {...f.register('accessories')} />
      <Field label="Notes" placeholder="Anything worth noting" {...f.register('notes')} />
      <Field label="Customer acknowledgement" required placeholder="Customer types their full name" error={e.customer_ack_name && 'The customer must type their name'} {...f.register('customer_ack_name', { required: true })} />
      {err && <div className="sm:col-span-2"><Alert tone="error">{err}</Alert></div>}
      <button disabled={m.isPending} className="btn-primary sm:col-span-2">{m.isPending ? 'Saving…' : 'Complete handover'}</button>
    </form>
  )
}

function ReturnPanel({ row, done }: PanelProps) {
  const f = useForm<ReturnForm>({ defaultValues: { fuel_level: 8 } })
  const [err, setErr] = useState('')
  const m = useMutation({
    mutationFn: ({ damage: d, charge_label, charge_amount, ...v }: ReturnForm) => api<{ total_charges: string }>(`/returns/${row.id}/`, { method: 'POST', json: { ...v, mileage_km: Number(v.mileage_km), fuel_level: Number(v.fuel_level), new_damage: damage(d), other_charges: charge_label && charge_amount ? [{ label: charge_label, amount: charge_amount }] : [] } }),
    onSuccess: (r) => done(`${row.reference} returned. Additional charges: ${money(r.total_charges, row.currency)}.`), onError: (x) => setErr(errorText(x)),
  })
  return (
    <form noValidate onSubmit={f.handleSubmit((v) => { setErr(''); m.mutate(v) })} className="grid gap-4 sm:grid-cols-2">
      <Field label="Mileage (km)" type="number" required hint={`Last recorded: ${row.mileage_km}`} error={f.formState.errors.mileage_km && 'Enter the mileage'} {...f.register('mileage_km', { required: true })} />
      <Select label="Fuel level" required {...f.register('fuel_level')}>{fuelOptions}</Select>
      <Field label="Exterior notes" placeholder="Paint, glass, tyres" {...f.register('exterior_notes')} />
      <Field label="Interior notes" placeholder="Seats, dashboard, smell" {...f.register('interior_notes')} />
      <TextArea className="sm:col-span-2" label="New damage" placeholder="Front door: dent" hint='One per line, "Area: description"' rows={3} {...f.register('damage')} />
      <Field label="Other charge description" placeholder="e.g. Cleaning" {...f.register('charge_label')} />
      <Field label="Other charge amount" inputMode="decimal" placeholder="0.00" {...f.register('charge_amount')} />
      <p className="text-sm text-muted sm:col-span-2">Late, mileage and fuel charges are calculated by the server from the booked rates.</p>
      {err && <div className="sm:col-span-2"><Alert tone="error">{err}</Alert></div>}
      <button disabled={m.isPending} className="btn-primary sm:col-span-2">{m.isPending ? 'Saving…' : 'Complete return'}</button>
    </form>
  )
}

function InspectPanel({ row, done }: PanelProps) {
  const [notes, setNotes] = useState('')
  const [err, setErr] = useState('')
  const m = useMutation({ mutationFn: (passed: boolean) => api(`/inspections/${row.id}/`, { method: 'POST', json: { passed, notes } }), onSuccess: () => done(`${row.reference} inspected.`), onError: (x) => setErr(errorText(x)) })
  return (
    <div className="space-y-4">
      <TextArea label="Inspection notes" placeholder="What the inspection found" rows={3} hint="Required if the vehicle fails." value={notes} onChange={(e) => setNotes(e.target.value)} />
      {err && <Alert tone="error">{err}</Alert>}
      <div className="grid gap-2 sm:grid-cols-2">
        <button type="button" disabled={m.isPending} onClick={() => m.mutate(true)} className="btn-success">Passed: make available</button>
        <button type="button" disabled={m.isPending} onClick={() => m.mutate(false)} className="btn-danger">Failed: mark damaged</button>
      </div>
    </div>
  )
}

const TITLES: Record<Mode, { tab: string; action: string; empty: string }> = {
  handover: { tab: 'Awaiting collection', action: 'Hand over', empty: 'No vehicles waiting to be collected' },
  return: { tab: 'Out on rental', action: 'Return', empty: 'No vehicles are out' },
  inspect: { tab: 'Awaiting inspection', action: 'Inspect', empty: 'Nothing to inspect' },
}

export function RentalsPage() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [mode, setMode] = useState<Mode>('handover')
  const [term, setTerm] = useState('')
  const [open, setOpen] = useState<BoardRow | null>(null)
  const q = useQuery({ queryKey: ['rental-board'], queryFn: () => api<Board>('/rentals/board/') })
  const done = (m: string) => { toast(m); setOpen(null); qc.invalidateQueries({ queryKey: ['rental-board'] }) }
  const onError = (x: unknown) => toast(errorText(x), 'error')
  const sign = useMutation({
    mutationFn: ({ row, name }: { row: BoardRow; name: string }) => api(`/rental-agreements/${row.agreement!.id}/sign/`, { method: 'POST', json: { typed_name: name, accept: true } }),
    onSuccess: () => done('Agreement countersigned.'), onError,
  })
  const countersign = async (row: BoardRow) => {
    const v = await ask({ title: `Countersign the agreement for ${row.reference}`, body: 'Typing your name is your electronic signature on behalf of the company.', confirmLabel: 'Sign agreement', fields: [{ name: 'name', label: 'Your full name', required: true }] })
    if (v) sign.mutate({ row, name: v.name })
  }
  const all: Record<Mode, BoardRow[]> = { handover: q.data?.collections ?? [], return: q.data?.active ?? [], inspect: q.data?.inspections ?? [] }
  const needle = term.toLowerCase()
  const rows = all[mode].filter((r) => `${r.reference} ${r.customer} ${r.vehicle}`.toLowerCase().includes(needle))
  return (
    <>
      <PageHeader title="Pickups and returns" description="Hand vehicles over, take them back and inspect them." />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Tabs label="Rental stages" value={mode} onChange={setMode} items={(Object.keys(TITLES) as Mode[]).map((m) => ({ value: m, label: TITLES[m].tab, count: all[m].length }))} />
        <SearchBox label="Search rentals" placeholder="Reference, customer or vehicle" value={term} onChange={setTerm} />
      </div>
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {q.isLoading ? <Loader variant="block" /> : rows.length === 0 ? <Card><Empty title={term ? 'No match' : TITLES[mode].empty} /></Card> : (
        <ul className="grid gap-4 lg:grid-cols-2">
          {rows.map((r) => {
            const due = Number(r.rental_due) + Number(r.deposit_due)
            const overdue = mode === 'return' && new Date(r.end_at) < new Date()
            return (
              <li key={r.id} className="card flex flex-col p-5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div><p className="font-bold text-strong">{r.vehicle}</p><p className="text-sm text-muted">{r.reference} · {r.customer} · {r.phone}</p></div>
                  {overdue ? <Badge status="overdue" /> : mode === 'handover' && <Badge tone={due > 0 ? 'red' : 'green'}>{due > 0 ? `Due ${money(due.toFixed(2), r.currency)}` : 'Paid'}</Badge>}
                </div>
                <p className="mt-3 text-sm">{dateTime(r.start_at)} <span aria-hidden>→</span><span className="sr-only">to</span> {dateTime(r.end_at)}</p>
                <p className="text-xs text-muted">Agreement: {r.agreement ? words(r.agreement.status) : 'not issued'}</p>
                <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
                  <button type="button" className="btn-primary btn-sm" onClick={() => setOpen(r)}>{TITLES[mode].action}</button>
                  {r.agreement && <button type="button" className="btn-secondary btn-sm" onClick={() => downloadFile(`/rental-agreements/${r.agreement!.id}/pdf/`, `${r.reference}-agreement.pdf`).catch(onError)}><Download size={14} />Agreement</button>}
                  {mode === 'handover' && r.agreement && <button type="button" className="btn-ghost btn-sm" onClick={() => countersign(r)}><PenLine size={14} />Countersign</button>}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {open && (
        <Modal wide title={`${TITLES[mode].action}: ${open.vehicle}`} description={`${open.reference} · ${open.customer}`} onClose={() => setOpen(null)}>
          {mode === 'handover' ? <HandoverPanel row={open} done={done} /> : mode === 'return' ? <ReturnPanel row={open} done={done} /> : <InspectPanel row={open} done={done} />}
        </Modal>
      )}
    </>
  )
}
