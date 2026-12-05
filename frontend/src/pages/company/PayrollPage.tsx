import { useState } from 'react'
import { useFieldArray, useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Plus, Trash2, Wallet } from 'lucide-react'
import { api, downloadFile, errorText } from '../../lib/api'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, Field, PageHeader, Select, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'
import { DataTable } from '../../ui/table'

interface Person { id: string; name: string; role: string }
interface Structure { id: string; employee_name: string; basis: string; base_amount: string; commission_percent: string; effective_from: string }
interface Run { id: string; frequency: string; period_start: string; period_end: string; status: string; total_net: string; employees: number }
interface Item { id: string; employee_name: string; basic: string; gross: string; taxes: string; deductions: string; net: string; currency: string; paid_at: string | null; payslip_number: string; lines: { name: string; amount: string; kind: string }[] }
interface StructureForm { employee: string; basis: string; base_amount: string; commission_percent: string; effective_from: string; components: { name: string; kind: string; calculation: string; value: string }[] }
interface RunForm { frequency: string; period_start: string; period_end: string }

function usePayrollRefresh() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  return (m: string) => { toast(m); ['structures', 'runs', 'run'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })) }
}

function StructureModal({ onClose }: { onClose: () => void }) {
  const { toast } = useFeedback()
  const refresh = usePayrollRefresh()
  const people = useQuery({ queryKey: ['pay-people'], queryFn: () => api<Person[]>('/payroll/employees/') })
  const f = useForm<StructureForm>({ defaultValues: { basis: 'monthly', commission_percent: '0', components: [] } })
  const components = useFieldArray({ control: f.control, name: 'components' })
  const add = useMutation({
    mutationFn: (v: StructureForm) => api('/payroll/structures/', { method: 'POST', json: v }),
    onSuccess: () => { refresh('Salary structure saved.'); onClose() }, onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Modal wide title="Set a salary structure" onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => add.mutate(v))} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Employee" required {...f.register('employee')}><option value="">Select</option>{people.data?.map((p) => <option key={p.id} value={p.id}>{p.name} ({words(p.role)})</option>)}</Select>
          <Select label="Basis" {...f.register('basis')}><option value="monthly">Monthly salary</option><option value="weekly">Weekly salary</option><option value="daily">Daily wage</option><option value="commission">Commission (monthly)</option></Select>
          <Field label="Basic amount" required inputMode="decimal" placeholder="0.00" {...f.register('base_amount')} />
          <Field label="Commission %" placeholder="e.g. 5" inputMode="decimal" {...f.register('commission_percent')} />
          <Field label="Effective from" required type="date" {...f.register('effective_from')} />
        </div>
        {components.fields.map((c, n) => (
          <div key={c.id} className="grid gap-2 rounded-xl border border-line p-3 sm:grid-cols-[1fr_1fr_1fr_6rem_auto]">
            <input required aria-label="Component name" placeholder="e.g. Transport" className="input !mt-0" {...f.register(`components.${n}.name`)} />
            <select aria-label="Component type" className="input !mt-0" {...f.register(`components.${n}.kind`)}><option value="allowance">Allowance</option><option value="bonus">Bonus</option><option value="deduction">Deduction</option><option value="tax">Tax / statutory</option></select>
            <select aria-label="Calculation" className="input !mt-0" {...f.register(`components.${n}.calculation`)}><option value="fixed">Fixed amount</option><option value="percent_of_basic">% of basic</option></select>
            <input required aria-label="Value" inputMode="decimal" placeholder="Value" className="input !mt-0" {...f.register(`components.${n}.value`)} />
            <button type="button" onClick={() => components.remove(n)} className="btn-ghost btn-sm" aria-label="Remove component"><Trash2 size={15} /></button>
          </div>
        ))}
        <button type="button" onClick={() => components.append({ name: '', kind: 'allowance', calculation: 'fixed', value: '' })} className="btn-secondary btn-sm"><Plus size={14} />Add allowance or deduction</button>
        <button disabled={add.isPending} className="btn-primary w-full">{add.isPending ? 'Saving…' : 'Save structure'}</button>
      </form>
    </Modal>
  )
}

function RunModal({ structures, onClose, onCreated }: { structures: Structure[]; onClose: () => void; onCreated: (id: string) => void }) {
  const { toast } = useFeedback()
  const refresh = usePayrollRefresh()
  const [days, setDays] = useState<Record<string, number>>({})
  const people = useQuery({ queryKey: ['pay-people'], queryFn: () => api<Person[]>('/payroll/employees/') })
  const f = useForm<RunForm>({ defaultValues: { frequency: 'monthly' } })
  const frequency = f.watch('frequency')
  const create = useMutation({
    mutationFn: (v: RunForm) => api<Run & { skipped: string[] }>('/payroll/runs/', { method: 'POST', json: { ...v, days_worked: days } }),
    onSuccess: (r) => { refresh(`Payroll drafted for ${r.employees} employee(s). ${r.skipped.join('; ')}`); onCreated(r.id); onClose() },
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Modal title="Run payroll" description="Creates a draft you review before approving." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => create.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Select className="sm:col-span-2" label="Frequency" {...f.register('frequency')}><option value="monthly">Monthly</option><option value="weekly">Weekly</option><option value="daily">Daily wages</option><option value="commission">Commission</option></Select>
        <Field label="From" required type="date" {...f.register('period_start')} />
        <Field label="To" required type="date" {...f.register('period_end')} />
        {frequency === 'daily' && structures.filter((s) => s.basis === 'daily').map((s) => {
          const person = people.data?.find((p) => p.name === s.employee_name)
          return person ? <Field key={s.id} label={`${s.employee_name}: days worked`} type="number" min={0} max={31} onChange={(e) => setDays({ ...days, [person.id]: Number(e.target.value) })} /> : null
        })}
        <button disabled={create.isPending} className="btn-primary sm:col-span-2">{create.isPending ? 'Calculating…' : 'Calculate'}</button>
      </form>
    </Modal>
  )
}

function RunDetail({ id }: { id: string }) {
  const { ask, toast } = useFeedback()
  const refresh = usePayrollRefresh()
  const detail = useQuery({ queryKey: ['run', id], queryFn: () => api<Run & { items: Item[] }>(`/payroll/runs/${id}/`) })
  const onError = (e: unknown) => toast(errorText(e), 'error')
  const act = useMutation({ mutationFn: (path: string) => api(path, { method: 'POST' }), onSuccess: () => refresh('Payroll updated.'), onError })
  const adjust = useMutation({ mutationFn: ({ item, ...body }: { item: string; kind: string; name: string; amount: string }) => api(`/payroll/items/${item}/adjust/`, { method: 'POST', json: body }), onSuccess: () => refresh('Adjustment added.'), onError })
  const pay = useMutation({ mutationFn: ({ item, ...body }: { item: string; method: string; reference: string }) => api(`/payroll/items/${item}/pay/`, { method: 'POST', json: body }), onSuccess: () => refresh('Salary payment recorded.'), onError })
  const d = detail.data
  if (!d) return detail.isError ? <Alert tone="error">{errorText(detail.error)}</Alert> : <Loader variant="block" />

  const askAdjust = async (i: Item) => {
    const v = await ask({ title: `Adjust ${i.employee_name}`, confirmLabel: 'Add adjustment', fields: [
      { name: 'kind', label: 'Type', type: 'select', options: ['bonus', 'overtime', 'allowance', 'deduction', 'tax'].map((k) => [k, words(k)]), initial: 'bonus', required: true },
      { name: 'name', label: 'Description', required: true }, { name: 'amount', label: 'Amount', type: 'number', required: true },
    ] })
    if (v) adjust.mutate({ item: i.id, kind: v.kind, name: v.name, amount: v.amount })
  }
  const askPay = async (i: Item) => {
    const v = await ask({ title: `Record payment of ${money(i.net, i.currency)} to ${i.employee_name}`, body: 'Record it only once the money has been paid.', confirmLabel: 'Record payment', fields: [
      { name: 'method', label: 'Method', type: 'select', options: ['bank_transfer', 'mobile_money', 'cash', 'cheque'].map((k) => [k, words(k)]), initial: 'bank_transfer', required: true },
      { name: 'reference', label: 'Payment reference' },
    ] })
    if (v) pay.mutate({ item: i.id, method: v.method, reference: v.reference })
  }
  const confirmRun = async (verb: 'approve' | 'cancel') => {
    if (await ask({ title: `${words(verb)} this payroll?`, danger: verb === 'cancel', confirmLabel: verb === 'approve' ? 'Approve' : 'Cancel payroll' })) act.mutate(`/payroll/runs/${d.id}/${verb}/`)
  }
  return (
    <Card title={`${date(d.period_start)} – ${date(d.period_end)}`} description={<Badge status={d.status} />} flush
          actions={<span className="flex gap-2">
            {d.status === 'draft' && <button type="button" className="btn-success btn-sm" onClick={() => confirmRun('approve')}>Approve</button>}
            {['draft', 'approved'].includes(d.status) && <button type="button" className="btn-ghost btn-sm" onClick={() => confirmRun('cancel')}>Cancel run</button>}
          </span>}>
      <DataTable caption="Payroll items" rows={d.items} rowKey={(i) => i.id} empty={{ title: 'No employees in this run' }}
        columns={[
          { header: 'Employee', cell: (i) => <span><span className="font-semibold text-strong">{i.employee_name}</span><span className="block text-xs text-muted">{i.lines.map((l) => `${l.name} ${l.amount}`).join(', ')}</span></span> },
          { header: 'Gross', align: 'right', cell: (i) => money(i.gross, i.currency) },
          { header: 'Tax', align: 'right', cell: (i) => money(i.taxes, i.currency) },
          { header: 'Deductions', align: 'right', cell: (i) => money(i.deductions, i.currency) },
          { header: 'Net', align: 'right', cell: (i) => <b>{money(i.net, i.currency)}</b> },
          { header: '', align: 'right', cell: (i) => (
            <span className="flex justify-end gap-2">
              {d.status === 'draft' && <button type="button" className="btn-secondary btn-sm" onClick={() => askAdjust(i)}>Adjust</button>}
              {d.status === 'approved' && !i.paid_at && <button type="button" className="btn-primary btn-sm" onClick={() => askPay(i)}>Record payment</button>}
              {i.paid_at && <button type="button" className="btn-secondary btn-sm" onClick={() => downloadFile(`/payroll/items/${i.id}/payslip/`, `${i.payslip_number}.pdf`).catch(onError)}><Download size={14} />Payslip</button>}
            </span>
          ) },
        ]} />
    </Card>
  )
}

export function PayrollPage() {
  const [tab, setTab] = useState<'runs' | 'structures'>('runs')
  const [adding, setAdding] = useState(false)
  const [openRun, setOpenRun] = useState('')
  const structures = useQuery({ queryKey: ['structures'], queryFn: () => api<Structure[]>('/payroll/structures/') })
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api<Run[]>('/payroll/runs/') })
  return (
    <div className="space-y-5">
      <PageHeader title="Payroll" actions={<button type="button" className="btn-primary" onClick={() => setAdding(true)}><Plus size={16} />{tab === 'runs' ? 'Run payroll' : 'Set salary'}</button>} />
      <Tabs label="Payroll sections" value={tab} onChange={setTab} items={[{ value: 'runs', label: 'Payroll runs' }, { value: 'structures', label: 'Salary structures', count: structures.data?.length }]} />
      <Card flush>
        {tab === 'runs' ? (
          <DataTable caption="Payroll runs" rows={runs.data} loading={runs.isLoading} rowKey={(r) => r.id} empty={{ title: 'No payroll has been run', icon: <Wallet size={20} /> }}
            columns={[
              { header: 'Period', cell: (r) => <button type="button" className="link" onClick={() => setOpenRun(r.id)}>{date(r.period_start)} – {date(r.period_end)}</button> },
              { header: 'Frequency', cell: (r) => words(r.frequency) },
              { header: 'Employees', cell: (r) => r.employees },
              { header: 'Net total', align: 'right', cell: (r) => money(r.total_net) },
              { header: 'Status', cell: (r) => <Badge status={r.status} /> },
              { header: '', align: 'right', cell: (r) => <button type="button" className="btn-secondary btn-sm" onClick={() => setOpenRun(r.id)}>Open</button> },
            ]} />
        ) : (
          <DataTable caption="Salary structures" rows={structures.data} loading={structures.isLoading} rowKey={(s) => s.id} empty={{ title: 'No salary structures yet' }}
            columns={[
              { header: 'Employee', cell: (s) => <span className="font-semibold text-strong">{s.employee_name}</span> },
              { header: 'Basis', cell: (s) => words(s.basis) },
              { header: 'Basic', align: 'right', cell: (s) => money(s.base_amount) },
              { header: 'Commission', cell: (s) => (s.basis === 'commission' ? `${s.commission_percent}%` : '—') },
              { header: 'From', cell: (s) => date(s.effective_from) },
            ]} />
        )}
      </Card>
      {tab === 'runs' && openRun && <RunDetail key={openRun} id={openRun} />}
      {adding && (tab === 'runs' ? <RunModal structures={structures.data ?? []} onClose={() => setAdding(false)} onCreated={setOpenRun} /> : <StructureModal onClose={() => setAdding(false)} />)}
    </div>
  )
}

interface Mine { structure: { basis: string; base_amount: string; commission_percent: string; effective_from: string; components: { name: string; kind: string; calculation: string; value: string }[] } | null; history: (Item & { period_start: string; period_end: string })[] }

export function MySalaryPage() {
  const { toast } = useFeedback()
  const q = useQuery({ queryKey: ['my-salary'], queryFn: () => api<Mine>('/payroll/me/') })
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Alert tone="error">{errorText(q.error)}</Alert>
  const s = q.data.structure
  return (
    <div className="space-y-5">
      <PageHeader title="My salary" />
      <Card title="Current structure">
        {s ? (
          <>
            <p className="tabular text-2xl font-bold">{money(s.base_amount)} <span className="text-sm font-medium text-muted">{words(s.basis)}{s.basis === 'commission' && ` + ${s.commission_percent}% commission`}, from {date(s.effective_from)}</span></p>
            <ul className="mt-3 space-y-1 text-sm">{s.components.map((c) => <li key={c.name}>{c.name} ({words(c.kind)}): {c.value}{c.calculation === 'percent_of_basic' && '% of basic'}</li>)}</ul>
          </>
        ) : <Empty title="No salary structure has been set for you" />}
      </Card>
      <Card title="Payment history" flush>
        <DataTable caption="Salary payments" rows={q.data.history} rowKey={(i) => i.id} empty={{ title: 'No payments yet' }}
          columns={[
            { header: 'Period', cell: (i) => `${date(i.period_start)} – ${date(i.period_end)}` },
            { header: 'Gross', align: 'right', cell: (i) => money(i.gross, i.currency) },
            { header: 'Deductions', align: 'right', cell: (i) => `${money(i.deductions, i.currency)} + tax ${money(i.taxes, i.currency)}` },
            { header: 'Net', align: 'right', cell: (i) => <b>{money(i.net, i.currency)}</b> },
            { header: 'Paid', cell: (i) => (i.paid_at ? date(i.paid_at) : <Badge status="approved" />) },
            { header: '', align: 'right', cell: (i) => i.paid_at && <button type="button" className="btn-secondary btn-sm" onClick={() => downloadFile(`/payroll/items/${i.id}/payslip/`, `${i.payslip_number}.pdf`).catch((e) => toast(errorText(e), 'error'))}><Download size={14} />Payslip</button> },
          ]} />
      </Card>
    </div>
  )
}
