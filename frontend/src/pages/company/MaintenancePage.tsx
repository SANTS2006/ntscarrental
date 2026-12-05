import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Plus, Wrench } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { date, dateTime, money, words } from '../../ui/format'
import { Badge, Card, Empty, Field, PageHeader, Pager, Select, Tabs } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'

interface Job { id: string; vehicle_name: string; registration: string; type_name: string; description: string; status: string; start_at: string; end_at: string; cost: string | null; service_provider: string }
interface Reminder { vehicle_name: string; label: string; due_date: string | null; overdue: boolean; detail: string }
interface Vehicle { id: string; name: string; registration_number: string }
interface Expense { id: string; vehicle_name: string | null; category: string; amount: string; currency: string; expense_date: string; description: string; voided_at: string | null }
interface Profit { currency: string; vehicles: { vehicle: string; vehicle_name: string; rental_income: string; deposit_recoveries: string; expenses: string; profit: string }[] }
type Section = 'jobs' | 'expenses' | 'profit'

const CATEGORIES = ['fuel', 'maintenance', 'repairs', 'spare_parts', 'insurance', 'registration', 'operating']
const jobSchema = z.object({ vehicle: z.string().min(1, 'Choose a vehicle'), maintenance_type: z.string().min(1, 'Choose a type'), description: z.string().min(3, 'Describe the work'), service_provider: z.string().optional(), start_at: z.string().min(1, 'Set the start'), end_at: z.string().min(1, 'Set the end') })
const expenseSchema = z.object({ vehicle: z.string().optional(), category: z.string(), amount: z.string().regex(/^\d+(\.\d{1,2})?$/, 'Enter an amount'), expense_date: z.string().min(1, 'Set the date'), description: z.string().min(2, 'Describe the cost'), vendor: z.string().optional() })

function useVehicleOptions() {
  const vehicles = useQuery({ queryKey: ['vehicles'], queryFn: () => fetchAll<Vehicle>('/vehicles/') })
  return vehicles.data?.results.map((v) => <option key={v.id} value={v.id}>{v.name} ({v.registration_number})</option>)
}

function useRefresh() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  return (m: string) => { toast(m); ['jobs', 'expenses', 'profit', 'reminders', 'vehicles'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })) }
}

function JobForm({ onClose }: { onClose: () => void }) {
  const { toast } = useFeedback()
  const refresh = useRefresh()
  const options = useVehicleOptions()
  const types = useQuery({ queryKey: ['mtypes'], queryFn: () => api<{ id: string; name: string }[]>('/maintenance-types/') })
  const f = useForm<z.infer<typeof jobSchema>>({ resolver: zodResolver(jobSchema) })
  const e = f.formState.errors
  const create = useMutation({
    mutationFn: (v: z.infer<typeof jobSchema>) => api('/maintenance/', { method: 'POST', json: v }),
    onSuccess: () => { refresh('Job scheduled; the vehicle is blocked for that window.'); onClose() }, onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal wide title="Schedule maintenance" description="The vehicle cannot be booked during this window." onClose={onClose}>
      <form noValidate onSubmit={f.handleSubmit((v) => create.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Select label="Vehicle" required error={e.vehicle?.message} {...f.register('vehicle')}><option value="">Select</option>{options}</Select>
        <Select label="Type of work" required error={e.maintenance_type?.message} {...f.register('maintenance_type')}><option value="">Select</option>{types.data?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select>
        <Field className="sm:col-span-2" label="Description" required placeholder="What needs doing?" error={e.description?.message} {...f.register('description')} />
        <Field label="From" type="datetime-local" required error={e.start_at?.message} {...f.register('start_at')} />
        <Field label="Until" type="datetime-local" required error={e.end_at?.message} {...f.register('end_at')} />
        <Field className="sm:col-span-2" label="Service provider" placeholder="Garage name" {...f.register('service_provider')} />
        <button disabled={create.isPending} className="btn-primary sm:col-span-2">{create.isPending ? 'Scheduling…' : 'Schedule'}</button>
      </form>
    </Modal>
  )
}

function ExpenseForm({ onClose }: { onClose: () => void }) {
  const { toast } = useFeedback()
  const refresh = useRefresh()
  const options = useVehicleOptions()
  const f = useForm<z.infer<typeof expenseSchema>>({ resolver: zodResolver(expenseSchema), defaultValues: { category: 'fuel' } })
  const e = f.formState.errors
  const create = useMutation({
    mutationFn: (v: z.infer<typeof expenseSchema>) => api('/expenses/', { method: 'POST', json: { ...v, vehicle: v.vehicle || null } }),
    onSuccess: () => { refresh('Expense recorded.'); onClose() }, onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal wide title="Record an expense" onClose={onClose}>
      <form noValidate onSubmit={f.handleSubmit((v) => create.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Select label="Vehicle" {...f.register('vehicle')}><option value="">General expense</option>{options}</Select>
        <Select label="Category" {...f.register('category')}>{CATEGORIES.map((c) => <option key={c} value={c}>{words(c)}</option>)}</Select>
        <Field label="Amount" required inputMode="decimal" placeholder="0.00" error={e.amount?.message} {...f.register('amount')} />
        <Field label="Date" type="date" required error={e.expense_date?.message} {...f.register('expense_date')} />
        <Field label="Description" required placeholder="e.g. Diesel top-up" error={e.description?.message} {...f.register('description')} />
        <Field label="Vendor" placeholder="e.g. City Auto Garage" {...f.register('vendor')} />
        <button disabled={create.isPending} className="btn-primary sm:col-span-2">{create.isPending ? 'Saving…' : 'Record expense'}</button>
      </form>
    </Modal>
  )
}

function Jobs() {
  const { ask, toast } = useFeedback()
  const refresh = useRefresh()
  const q = usePage<Job>(['jobs'], '/maintenance/')
  const act = useMutation({
    mutationFn: ({ j, verb, cost }: { j: Job; verb: 'start' | 'complete' | 'cancel'; cost?: string }) => api(`/maintenance/${j.id}/${verb}/`, { method: 'POST', json: verb === 'complete' ? { cost: cost || null } : {} }),
    onSuccess: () => refresh('Job updated.'), onError: (e) => toast(errorText(e), 'error'),
  })
  const complete = async (j: Job) => {
    const v = await ask({ title: `Complete the job on ${j.vehicle_name}?`, confirmLabel: 'Complete job', fields: [{ name: 'cost', label: 'Final cost (leave empty if none)', type: 'number' }] })
    if (v) act.mutate({ j, verb: 'complete', cost: v.cost })
  }
  const cancel = async (j: Job) => {
    if (await ask({ title: `Cancel the job on ${j.vehicle_name}?`, danger: true, confirmLabel: 'Cancel job' })) act.mutate({ j, verb: 'cancel' })
  }
  return (
    <Card flush>
      <DataTable caption="Maintenance jobs" rows={q.rows} loading={q.isLoading} rowKey={(j) => j.id} empty={{ title: 'No maintenance jobs', icon: <Wrench size={20} /> }}
        columns={[
          { header: 'Vehicle', cell: (j) => <span><span className="font-semibold text-strong">{j.vehicle_name}</span><span className="block text-xs text-muted">{j.registration}</span></span> },
          { header: 'Work', cell: (j) => <span>{j.type_name}<span className="block text-xs text-muted">{j.description}{j.service_provider && ` · ${j.service_provider}`}</span></span> },
          { header: 'Starts', cell: (j) => dateTime(j.start_at) },
          { header: 'Cost', align: 'right', cell: (j) => (j.cost ? money(j.cost) : '—') },
          { header: 'Status', cell: (j) => <Badge status={j.status} /> },
          { header: '', align: 'right', cell: (j) => (
            <span className="flex justify-end gap-2">
              {j.status === 'scheduled' && <button type="button" className="btn-secondary btn-sm" onClick={() => act.mutate({ j, verb: 'start' })}>Start</button>}
              {['scheduled', 'in_progress'].includes(j.status) && <>
                <button type="button" className="btn-success btn-sm" onClick={() => complete(j)}>Complete</button>
                <button type="button" className="btn-ghost btn-sm" onClick={() => cancel(j)}>Cancel</button>
              </>}
            </span>
          ) },
        ]} />
      <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
    </Card>
  )
}

function Expenses() {
  const { ask, toast } = useFeedback()
  const refresh = useRefresh()
  const q = usePage<Expense>(['expenses'], '/expenses/')
  const voidIt = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api(`/expenses/${id}/void/`, { method: 'POST', json: { reason } }),
    onSuccess: () => refresh('Expense voided.'), onError: (e) => toast(errorText(e), 'error'),
  })
  const askVoid = async (x: Expense) => {
    const v = await ask({ title: `Void ${money(x.amount, x.currency)}?`, body: 'The record stays, marked as voided.', danger: true, confirmLabel: 'Void expense', fields: [{ name: 'reason', label: 'Reason', required: true }] })
    if (v) voidIt.mutate({ id: x.id, reason: v.reason })
  }
  return (
    <Card flush>
      <DataTable caption="Expenses" rows={q.rows} loading={q.isLoading} rowKey={(x) => x.id} empty={{ title: 'No expenses recorded' }}
        columns={[
          { header: 'Date', cell: (x) => date(x.expense_date) },
          { header: 'Category', cell: (x) => words(x.category) },
          { header: 'Vehicle', cell: (x) => x.vehicle_name ?? 'General' },
          { header: 'Description', cell: (x) => <span className={x.voided_at ? 'text-slate-400 line-through' : ''}>{x.description}</span> },
          { header: 'Amount', align: 'right', cell: (x) => <b className={`tabular ${x.voided_at ? 'text-slate-400 line-through' : ''}`}>{money(x.amount, x.currency)}</b> },
          { header: '', align: 'right', cell: (x) => (x.voided_at ? <Badge status="voided" /> : <button type="button" className="btn-ghost btn-sm" onClick={() => askVoid(x)}>Void</button>) },
        ]} />
      <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
    </Card>
  )
}

function Profitability() {
  const profit = useQuery({ queryKey: ['profit'], queryFn: () => api<Profit>('/maintenance/profitability/') })
  const c = profit.data?.currency
  return (
    <Card title="Vehicle profitability" description="Last 30 days." flush>
      <DataTable caption="Vehicle profitability" rows={profit.data?.vehicles} loading={profit.isLoading} rowKey={(v) => v.vehicle} empty={{ title: 'No figures yet' }}
        columns={[
          { header: 'Vehicle', cell: (v) => v.vehicle_name },
          { header: 'Rental income', align: 'right', cell: (v) => money(v.rental_income, c) },
          { header: 'Deposit recoveries', align: 'right', cell: (v) => money(v.deposit_recoveries, c) },
          { header: 'Expenses', align: 'right', cell: (v) => money(v.expenses, c) },
          { header: 'Profit', align: 'right', cell: (v) => <b className={Number(v.profit) < 0 ? 'text-red-600' : ''}>{money(v.profit, c)}</b> },
        ]} />
    </Card>
  )
}

export function MaintenancePage() {
  const { user } = useAuth()
  const can = (p: string) => !!user?.permissions.includes(p)
  const tabs = [
    ...(can('maintenance.manage') ? [{ value: 'jobs' as Section, label: 'Jobs' }] : []),
    ...(can('expenses.manage') ? [{ value: 'expenses' as Section, label: 'Expenses' }] : []),
    ...(can('reports.view') ? [{ value: 'profit' as Section, label: 'Profitability' }] : []),
  ]
  const [tab, setTab] = useState<Section | undefined>(tabs[0]?.value)
  const [adding, setAdding] = useState<'job' | 'expense' | null>(null)
  const reminders = useQuery({ queryKey: ['reminders'], queryFn: () => api<Reminder[]>('/maintenance/reminders/') })
  return (
    <div className="space-y-5">
      <PageHeader title="Maintenance" description="Service work, running costs and what is due."
                  actions={<>
                    {can('expenses.manage') && <button type="button" className="btn-secondary" onClick={() => setAdding('expense')}><Plus size={16} />Record expense</button>}
                    {can('maintenance.manage') && <button type="button" className="btn-primary" onClick={() => setAdding('job')}><Wrench size={16} />Schedule work</button>}
                  </>} />
      <Card title="Due in the next 30 days" flush>
        {reminders.data?.length === 0 ? <Empty title="Nothing is due" /> : (
          <ul className="max-h-64 divide-y divide-line overflow-y-auto">
            {reminders.data?.map((r, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 px-5 py-2.5 text-sm">
                {r.overdue && <AlertTriangle size={15} className="text-red-600" aria-label="Overdue" />}
                <b>{r.vehicle_name}</b><span>{r.label}</span><span className="text-muted">{r.due_date ? date(r.due_date) : r.detail}</span>
                {r.overdue && <Badge status="overdue" />}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {tabs.length > 1 && tab && <Tabs label="Maintenance sections" value={tab} onChange={setTab} items={tabs} />}
      {tab === 'jobs' && <Jobs />}
      {tab === 'expenses' && <Expenses />}
      {tab === 'profit' && <Profitability />}
      {adding === 'job' && <JobForm onClose={() => setAdding(null)} />}
      {adding === 'expense' && <ExpenseForm onClose={() => setAdding(null)} />}
    </div>
  )
}
