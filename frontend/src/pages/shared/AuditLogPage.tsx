// The record of important actions. The server decides whose records each administrator may see.
import { useDeferredValue, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { History } from 'lucide-react'
import { errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Seo } from '../../lib/site'
import { dateTime, words } from '../../ui/format'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Alert, Card, Field, PageHeader, Pager, SearchBox } from '../../ui/kit'
import { Modal } from '../../ui/feedback'
import { DataTable } from '../../ui/table'

interface Entry {
  id: string; created_at: string; action: string; actor: { name: string; email: string } | null; company: string | null
  resource_type: string; resource_id: string; ip_address: string | null
  metadata: Record<string, unknown>; before: unknown; after: unknown
}

const title = (action: string) => words(action.replace(/\./g, ': '))

export function AuditLogPage() {
  const { user } = useAuth()
  const platform = user?.role === 'platform_admin'
  const [term, setTerm] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [open, setOpen] = useState<Entry | null>(null)
  const search = useDeferredValue(term.trim())
  const q = usePage<Entry>(['audit-log'], `/audit-logs/?${new URLSearchParams({ search, from, to })}`, { enabled: platform || user?.role === 'company_admin' })
  if (user && !platform && user.role !== 'company_admin') return <Navigate to="/company" replace />
  const details = open ? Object.entries({ Details: open.metadata, Before: open.before, After: open.after }).filter(([, v]) => v && Object.keys(v as object).length) : []
  return (
    <>
      <Seo title="Audit log" noindex />
      <PageHeader title="Audit log" description={platform ? 'Important actions across the platform.' : 'Important actions in your company.'} />
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <SearchBox label="Search the audit log" placeholder="Action or person" value={term} onChange={setTerm} />
        <Field label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        <Field label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
      </div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Audit log" rows={q.rows} loading={q.isLoading} rowKey={(e) => e.id} empty={{ title: 'Nothing recorded', icon: <History size={20} /> }}
          columns={[
            { header: 'When', cell: (e) => <span className="tabular whitespace-nowrap">{dateTime(e.created_at)}</span> },
            { header: 'Action', cell: (e) => <span className="font-semibold text-strong">{title(e.action)}</span> },
            { header: 'Who', cell: (e) => (e.actor ? <span>{e.actor.name}<span className="block text-xs text-muted">{e.actor.email}</span></span> : <span className="text-muted">Visitor or system</span>) },
            ...(platform ? [{ header: 'Company', cell: (e: Entry) => e.company ?? '—' }] : []),
            { header: 'Address', cell: (e) => e.ip_address ?? '—' },
            { header: '', align: 'right' as const, cell: (e) => <button type="button" className="btn-ghost btn-sm" onClick={() => setOpen(e)}>Details</button> },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
      {open && (
        <Modal wide title={title(open.action)} description={`${dateTime(open.created_at)} · ${open.resource_type} ${open.resource_id}`} onClose={() => setOpen(null)}>
          {!details.length && <p className="text-sm text-muted">No further details were recorded.</p>}
          {details.map(([heading, value]) => (
            <section key={heading} className="mb-4">
              <h3 className="mb-1 text-sm font-semibold text-strong">{heading}</h3>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-xl border border-line bg-mist p-3 text-xs text-body">{JSON.stringify(value, null, 2)}</pre>
            </section>
          ))}
        </Modal>
      )}
    </>
  )
}
