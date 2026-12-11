import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { Alert, Card, Field, PageHeader, Select } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

type Row = Record<string, string | null> & { id: string; label: string }
interface Registry { resources: Record<string, { label: string; fields: string[]; deletable?: boolean }> }
interface Listing { results: Row[]; deleted: { id: string; label: string; reason: string; deleted_at: string }[] }
interface CompanyRow { id: string; name: string }

export function GlobalDataPage() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [tenant, setTenant] = useState('')
  const [resource, setResource] = useState('vehicles')
  const [q, setQ] = useState('')
  const reg = useQuery({ queryKey: ['gd-reg'], queryFn: () => api<Registry>('/platform/data/') })
  const companies = useQuery({ queryKey: ['gd-companies'], queryFn: () => api<{ results: CompanyRow[] }>('/platform/tenants/?page_size=100') })
  const key = ['gd', tenant, resource, q]
  const list = useQuery({ queryKey: key, enabled: !!tenant, queryFn: () => api<Listing>(`/platform/data/?resource=${resource}&tenant=${tenant}&q=${encodeURIComponent(q)}`) })
  const refresh = () => qc.invalidateQueries({ queryKey: ['gd'] })
  const fields = reg.data?.resources[resource]?.fields ?? []

  const edit = async (row: Row) => {
    const v = await ask({ title: `Edit ${row.label}`, body: 'Change what is wrong and say why. The change is recorded with the old and new values.',
      fields: [...fields.map((f) => ({ name: f, label: f.replace(/_/g, ' '), type: 'text' as const, initial: row[f] ?? '' })), { name: 'reason', label: 'Reason', type: 'textarea' as const }], confirmLabel: 'Save change' })
    if (!v) return
    const { reason, ...all } = v as Record<string, string>
    const changes = Object.fromEntries(Object.entries(all).filter(([k, val]) => (row[k] ?? '') !== val))
    try { await api(`/platform/data/${resource}/${row.id}/`, { method: 'PATCH', json: { changes, reason } }); toast('Record updated.'); refresh() } catch (e) { toast(errorText(e), 'error') }
  }
  const remove = async (row: Row) => {
    const v = await ask({ title: `Delete ${row.label}?`, body: 'A copy is kept so it can be restored. Records that bookings depend on cannot be deleted.', danger: true, confirmLabel: 'Delete', fields: [{ name: 'reason', label: 'Reason', type: 'textarea' }] })
    if (!v) return
    try { await api(`/platform/data/${resource}/${row.id}/`, { method: 'DELETE', json: { reason: (v as Record<string, string>).reason } }); toast('Record deleted. It can be restored below.'); refresh() } catch (e) { toast(errorText(e), 'error') }
  }
  const restore = useMutation({ mutationFn: (id: string) => api(`/platform/data/restore/${id}/`, { method: 'POST' }), onSuccess: () => { toast('Record restored.'); refresh() }, onError: (e) => toast(errorText(e), 'error') })

  return (
    <>
      <PageHeader title="Company data" description="Correct a company's vehicles, branches, services, customers, staff and booking notes. People and bookings are never deleted here; deactivate a person instead. Payments, invoices and booking amounts cannot be changed." />
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Select label="Company" value={tenant} onChange={(e) => setTenant(e.target.value)}><option value="">Choose a company</option>{companies.data?.results.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
        <Select label="Kind of record" value={resource} onChange={(e) => setResource(e.target.value)}>{Object.entries(reg.data?.resources ?? {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</Select>
        <Field label="Search" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {list.isError && <Alert tone="error">{errorText(list.error)}</Alert>}
      {tenant && list.isLoading && <Loader />}
      {list.data && (
        <div className="space-y-5">
          <Card title="Records">
            {list.data.results.length === 0 ? <p className="text-sm text-muted">Nothing found.</p> : (
              <ul className="divide-y divide-line">{list.data.results.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"><span className="font-medium text-strong">{r.label}</span>
                  <span className="flex gap-2"><button className="btn-secondary" onClick={() => edit(r)}>Edit</button>{reg.data?.resources[resource]?.deletable !== false && <button className="btn-secondary" onClick={() => remove(r)}>Delete</button>}</span></li>))}</ul>)}
          </Card>
          {list.data.deleted.length > 0 && (
            <Card title="Deleted, can be restored"><ul className="divide-y divide-line">{list.data.deleted.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"><span><b>{d.label}</b> <span className="text-muted">· {d.reason}</span></span><button className="btn-secondary" onClick={() => restore.mutate(d.id)}>Restore</button></li>))}</ul></Card>)}
        </div>
      )}
    </>
  )
}
