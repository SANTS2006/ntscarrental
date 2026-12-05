import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { api, downloadFile, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { ColumnChart } from '../../ui/charts'
import { date, words } from '../../ui/format'
import { Alert, Card, Empty, Field, PageHeader, Select } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Entry { key: string; title: string; section: string; grouped: boolean }
interface Column { key: string; label: string; kind: 'text' | 'number' | 'money' | 'percent' }
interface Report { title: string; from: string; to: string; columns: Column[]; rows: Record<string, string | number>[]; totals: Record<string, string | number>; note: string }
interface Schedule { id: string; report: string; title: string; frequency: string; format: string; branch_name: string | null; last_sent_at: string | null; last_error: string }

const SHOWN = 500
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const PRESETS: [string, (now: Date) => [Date, Date]][] = [
  ['This month', (n) => [new Date(n.getFullYear(), n.getMonth(), 1), n]],
  ['Last month', (n) => [new Date(n.getFullYear(), n.getMonth() - 1, 1), new Date(n.getFullYear(), n.getMonth(), 0)]],
  ['This year', (n) => [new Date(n.getFullYear(), 0, 1), n]],
  ['Last year', (n) => [new Date(n.getFullYear() - 1, 0, 1), new Date(n.getFullYear() - 1, 11, 31)]],
  ['Last 5 years', (n) => [new Date(n.getFullYear() - 4, 0, 1), n]],
]

function EmailSchedules({ report, title, branch }: { report: string; title: string; branch: string }) {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [frequency, setFrequency] = useState('weekly')
  const [format, setFormat] = useState('pdf')
  const list = useQuery({ queryKey: ['report-schedules'], queryFn: () => api<Schedule[]>('/report-schedules/') })
  const done = (m: string) => { toast(m); qc.invalidateQueries({ queryKey: ['report-schedules'] }) }
  const onError = (e: unknown) => toast(errorText(e), 'error')
  const add = useMutation({ mutationFn: () => api('/report-schedules/', { method: 'POST', json: { report, frequency, format, branch: branch || null } }), onSuccess: () => done('Saved. The first email arrives when the current period ends.'), onError })
  const remove = useMutation({ mutationFn: (id: string) => api(`/report-schedules/${id}/`, { method: 'DELETE' }), onSuccess: () => done('Schedule stopped.'), onError })
  const stop = async (x: Schedule) => {
    if (await ask({ title: `Stop emailing “${x.title}”?`, danger: true, confirmLabel: 'Stop' })) remove.mutate(x.id)
  }
  return (
    <Card title="Email me automatically" description={`Sends “${title}” to your address.`}>
      <div className="flex flex-wrap items-end gap-3">
        <Select label="How often" value={frequency} onChange={(e) => setFrequency(e.target.value)}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></Select>
        <Select label="Format" value={format} onChange={(e) => setFormat(e.target.value)}><option value="pdf">PDF</option><option value="csv">CSV</option></Select>
        <button type="button" onClick={() => add.mutate()} disabled={add.isPending} className="btn-primary">Schedule</button>
      </div>
      {!!list.data?.length && (
        <ul className="mt-4 divide-y divide-line text-sm">
          {list.data.map((x) => (
            <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span>{x.title} · {words(x.frequency)} · {x.format.toUpperCase()} · {x.branch_name ?? 'All branches'}{x.last_sent_at && ` · last sent ${date(x.last_sent_at)}`}{x.last_error && <span className="text-red-600"> · {x.last_error}</span>}</span>
              <button type="button" onClick={() => stop(x)} className="btn-ghost btn-sm">Stop</button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

export function ReportsPage() {
  const { user } = useAuth()
  const { toast } = useFeedback()
  const [key, setKey] = useState('financial-summary')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [group, setGroup] = useState('month')
  const [branch, setBranch] = useState('')
  const [allocate, setAllocate] = useState('days')
  const companyWide = ['company_admin', 'accountant'].includes(user?.role ?? '')
  const catalogue = useQuery({ queryKey: ['report-catalogue'], queryFn: () => api<Entry[]>('/reports/') })
  const branches = useQuery({ queryKey: ['branches'], enabled: companyWide, queryFn: () => fetchAll<{ id: string; name: string }>('/branches/') })
  const current = catalogue.data?.find((r) => r.key === key)
  const params = new URLSearchParams()
  if (from) params.set('from', from)
  if (to) params.set('to', to)
  if (current?.grouped) params.set('group', group)
  if (branch) params.set('branch', branch)
  if (key === 'vehicle-profitability') params.set('allocate', allocate)
  const report = useQuery({ queryKey: ['report', key, from, to, group, branch, allocate], retry: false, queryFn: () => api<Report>(`/reports/${key}/?${params}`) })
  const download = (format: 'csv' | 'pdf') => downloadFile(`/reports/${key}/?${params}&export=${format}`, `${key}.${format}`).catch((e) => toast(errorText(e), 'error'))
  const sections = [...new Set(catalogue.data?.map((r) => r.section) ?? [])]
  const d = report.data
  const chartColumn = d?.columns.find((c) => c.key === 'revenue') ?? d?.columns.find((c) => c.key === 'total')
  const showChart = current?.grouped && chartColumn && d && d.rows.length > 1
  const numeric = (c: Column) => c.kind !== 'text'

  return (
    <div className="space-y-5">
      <PageHeader title="Reports" description="Figures come straight from your records."
                  actions={<>
                    <button type="button" onClick={() => download('csv')} className="btn-secondary"><Download size={15} />CSV</button>
                    <button type="button" onClick={() => download('pdf')} className="btn-secondary"><Download size={15} />PDF</button>
                  </>} />
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <Select label="Report" value={key} onChange={(e) => setKey(e.target.value)}>
            {sections.map((s) => <optgroup key={s} label={s}>{catalogue.data?.filter((r) => r.section === s).map((r) => <option key={r.key} value={r.key}>{r.title}</option>)}</optgroup>)}
          </Select>
          <Field label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          <Field label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          {current?.grouped && <Select label="Group by" value={group} onChange={(e) => setGroup(e.target.value)}><option value="day">Day</option><option value="week">Week</option><option value="month">Month</option><option value="year">Year</option></Select>}
          {companyWide && <Select label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)}><option value="">All branches</option>{branches.data?.results.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select>}
          {key === 'vehicle-profitability' && <Select label="Share overheads" value={allocate} onChange={(e) => setAllocate(e.target.value)}><option value="days">By days booked</option><option value="equal">Equally</option><option value="none">Do not share</option></Select>}
        </div>
        <div className="mt-4 flex flex-wrap gap-2">{PRESETS.map(([label, range]) => <button key={label} type="button" onClick={() => { const [a, b] = range(new Date()); setFrom(iso(a)); setTo(iso(b)) }} className="rounded-full border border-line px-3 py-1.5 text-xs font-semibold hover:bg-mist">{label}</button>)}</div>
      </Card>
      {report.isLoading && <Loader variant="page" />}
      {report.isError && <Alert tone="error">{errorText(report.error)}</Alert>}
      {showChart && (
        <Card title={`${chartColumn.label} by ${group}`}>
          <ColumnChart label={chartColumn.label} rows={d.rows.map((r) => ({ label: String(r.period), value: String(r[chartColumn.key]) }))} />
        </Card>
      )}
      {d && (
        <Card title={d.title} description={`${date(d.from)} to ${date(d.to)}${d.note ? ` · ${d.note}` : ''}`} flush>
          {d.rows.length === 0 ? <Empty title="No data for this period" /> : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead><tr>{d.columns.map((c) => <th key={c.key} scope="col" className={numeric(c) ? '!text-right' : ''}>{c.label}</th>)}</tr></thead>
                <tbody>{d.rows.slice(0, SHOWN).map((r, i) => <tr key={i}>{d.columns.map((c) => <td key={c.key} className={numeric(c) ? 'tabular text-right' : ''}>{r[c.key]}</td>)}</tr>)}</tbody>
                {Object.keys(d.totals).length > 0 && (
                  <tfoot><tr className="font-bold">{d.columns.map((c, i) => <td key={c.key} className={numeric(c) ? 'tabular text-right' : ''}>{i === 0 ? 'Total' : (d.totals[c.key] ?? '')}</td>)}</tr></tfoot>
                )}
              </table>
            </div>
          )}
          {d.rows.length > SHOWN && <p className="px-5 py-3 text-xs text-muted">Showing {SHOWN} of {d.rows.length} rows. Export CSV for all of them.</p>}
        </Card>
      )}
      {current && <EmailSchedules report={key} title={current.title} branch={branch} />}
    </div>
  )
}
