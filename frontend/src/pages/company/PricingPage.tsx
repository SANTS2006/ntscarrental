import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Tag } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { date, money, words } from '../../ui/format'
import { Badge, Card, Field, PageHeader, Select, Tabs } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { DataTable } from '../../ui/table'

interface Extra { id: string; name: string; kind: string; price: string; charged: string; max_quantity: number; is_active: boolean }
interface Rule { id: string; name: string; kind: string; adjustment_percent: string; start_date: string | null; end_date: string | null; min_days: number | null; is_active: boolean }
type ExtraForm = { name: string; kind: string; price: string; charged: string; max_quantity: number }
type RuleForm = { name: string; kind: string; adjustment_percent: string; start_date: string; end_date: string; min_days: string }

function useCreate<T>(path: string, key: string, message: string, onClose: () => void, body: (v: T) => unknown = (v) => v) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  return useMutation({
    mutationFn: (v: T) => api(path, { method: 'POST', json: body(v) }),
    onSuccess: () => { toast(message); qc.invalidateQueries({ queryKey: [key] }); onClose() },
    onError: (e) => toast(errorText(e), 'error'),
  })
}

function ExtraModal({ onClose }: { onClose: () => void }) {
  const f = useForm<ExtraForm>({ defaultValues: { kind: 'equipment', charged: 'per_day', max_quantity: 1 } })
  const add = useCreate<ExtraForm>('/extras/', 'extras', 'Extra added.', onClose, (v) => ({ ...v, max_quantity: Number(v.max_quantity) }))
  return (
    <Modal title="Add an extra" description="Optional items customers can add to a booking." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => add.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" required placeholder="e.g. Child seat" {...f.register('name')} />
        <Select label="Type" {...f.register('kind')}><option value="equipment">Equipment</option><option value="driver">Driver / chauffeur</option><option value="service">Service (delivery, pickup)</option><option value="insurance">Insurance option</option></Select>
        <Field label="Price" required inputMode="decimal" placeholder="0.00" {...f.register('price')} />
        <Select label="Charged" {...f.register('charged')}><option value="per_day">Per day</option><option value="per_rental">Per rental</option></Select>
        <Field label="Maximum quantity" type="number" min={1} max={20} {...f.register('max_quantity')} />
        <button disabled={add.isPending} className="btn-primary sm:col-span-2">Add extra</button>
      </form>
    </Modal>
  )
}

function RuleModal({ onClose }: { onClose: () => void }) {
  const f = useForm<RuleForm>({ defaultValues: { kind: 'seasonal' } })
  const kind = f.watch('kind')
  const add = useCreate<RuleForm>('/pricing-rules/', 'rules', 'Pricing rule added.', onClose,
    (v) => ({ ...v, start_date: v.start_date || null, end_date: v.end_date || null, min_days: v.min_days ? Number(v.min_days) : null }))
  return (
    <Modal title="Add a pricing rule" description="A positive percentage adds a surcharge; a negative one is a discount." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => add.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" required placeholder="e.g. December peak" {...f.register('name')} />
        <Select label="Type" {...f.register('kind')}><option value="seasonal">Seasonal</option><option value="holiday">Holiday</option><option value="weekend">Weekend</option><option value="promo">Promotion</option><option value="long_term">Long-term discount</option></Select>
        <Field label="Percentage" required inputMode="decimal" placeholder="15 or -10" {...f.register('adjustment_percent')} />
        {kind === 'long_term' ? <Field label="Minimum days" required type="number" min={1} {...f.register('min_days')} /> : <>
          <Field label="From" type="date" {...f.register('start_date')} />
          <Field label="To" type="date" {...f.register('end_date')} />
        </>}
        <button disabled={add.isPending} className="btn-primary sm:col-span-2">Add rule</button>
      </form>
    </Modal>
  )
}

export function PricingPage() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [tab, setTab] = useState<'extras' | 'rules'>('extras')
  const [adding, setAdding] = useState(false)
  const extras = useQuery({ queryKey: ['extras'], queryFn: () => fetchAll<Extra>('/extras/') })
  const rules = useQuery({ queryKey: ['rules'], queryFn: () => fetchAll<Rule>('/pricing-rules/') })
  const toggle = useMutation({
    mutationFn: ({ path, active }: { path: string; active: boolean }) => api(path, { method: 'PATCH', json: { is_active: !active } }),
    onSuccess: () => { toast('Updated.'); qc.invalidateQueries({ queryKey: ['extras'] }); qc.invalidateQueries({ queryKey: ['rules'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const switcher = (path: string, active: boolean) => <button type="button" className="btn-secondary btn-sm" onClick={() => toggle.mutate({ path, active })}>{active ? 'Turn off' : 'Turn on'}</button>
  return (
    <>
      <PageHeader title="Pricing and extras" description="The server prices every booking from these. Existing bookings keep their price."
                  actions={<button type="button" className="btn-primary" onClick={() => setAdding(true)}><Plus size={16} />{tab === 'extras' ? 'Add extra' : 'Add rule'}</button>} />
      <div className="mb-4"><Tabs label="Pricing sections" value={tab} onChange={setTab} items={[{ value: 'extras', label: 'Extras', count: extras.data?.results.length }, { value: 'rules', label: 'Pricing rules', count: rules.data?.results.length }]} /></div>
      <Card flush>
        {tab === 'extras' ? (
          <DataTable caption="Extras" rows={extras.data?.results} loading={extras.isLoading} rowKey={(x) => x.id} empty={{ title: 'No extras yet', icon: <Tag size={20} /> }}
            columns={[
              { header: 'Extra', cell: (x) => <span className="font-semibold text-strong">{x.name}</span> },
              { header: 'Type', cell: (x) => words(x.kind) },
              { header: 'Price', align: 'right', cell: (x) => <>{money(x.price)} <span className="text-xs text-muted">{words(x.charged)}</span></> },
              { header: 'Max', cell: (x) => x.max_quantity },
              { header: 'Status', cell: (x) => <Badge status={x.is_active ? 'active' : 'inactive'} /> },
              { header: '', align: 'right', cell: (x) => switcher(`/extras/${x.id}/`, x.is_active) },
            ]} />
        ) : (
          <DataTable caption="Pricing rules" rows={rules.data?.results} loading={rules.isLoading} rowKey={(r) => r.id} empty={{ title: 'No pricing rules yet', icon: <Tag size={20} /> }}
            columns={[
              { header: 'Rule', cell: (r) => <span className="font-semibold text-strong">{r.name}</span> },
              { header: 'Type', cell: (r) => words(r.kind) },
              { header: 'Adjustment', align: 'right', cell: (r) => `${Number(r.adjustment_percent) > 0 ? '+' : ''}${r.adjustment_percent}%` },
              { header: 'Applies', cell: (r) => (r.start_date ? `${date(r.start_date)} – ${date(r.end_date)}` : r.min_days ? `From ${r.min_days} days` : 'Always') },
              { header: 'Status', cell: (r) => <Badge status={r.is_active ? 'active' : 'inactive'} /> },
              { header: '', align: 'right', cell: (r) => switcher(`/pricing-rules/${r.id}/`, r.is_active) },
            ]} />
        )}
      </Card>
      {adding && (tab === 'extras' ? <ExtraModal onClose={() => setAdding(false)} /> : <RuleModal onClose={() => setAdding(false)} />)}
    </>
  )
}
