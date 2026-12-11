import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { Alert, Badge, Card, Field, PageHeader, Select } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Admin { id: string; email: string; full_name: string; permissions: string[] | null }
interface Team { permissions: Record<string, string>; templates: Record<string, string[]>; admins: Admin[]; temporary_password?: string }

export function TeamPage() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const q = useQuery({ queryKey: ['platform-team'], queryFn: () => api<Team>('/platform/admins/') })
  const [form, setForm] = useState({ full_name: '', email: '', template: 'support' })
  const [temp, setTemp] = useState<{ email: string; password: string } | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const done = (d: Team) => qc.setQueryData(['platform-team'], d)
  const invite = useMutation({
    mutationFn: () => api<Team>('/platform/admins/', { method: 'POST', json: form }),
    onSuccess: (d) => { done(d); setTemp({ email: form.email, password: d.temporary_password ?? '' }); setForm({ full_name: '', email: '', template: 'support' }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const save = useMutation({
    mutationFn: (v: { user: string; permissions: string[] | null }) => api<Team>('/platform/admins/', { method: 'PATCH', json: v }),
    onSuccess: (d) => { done(d); setEditing(null); toast('Permissions saved.') },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const d = q.data
  return (
    <>
      <PageHeader title="Platform team" description="Who may do what on the platform. A person with every permission can also manage this team." />
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {q.isLoading && <Loader />}
      {d && (
        <div className="space-y-5">
          <Card title="Add a team member">
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Full name" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
              <Field label="Email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
              <Select label="Role" value={form.template} onChange={(e) => setForm({ ...form, template: e.target.value })}>
                <option value="super">Super admin (everything)</option>{Object.keys(d.templates).map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
              </Select>
            </div>
            <button className="btn-primary mt-3" disabled={invite.isPending || !form.email || !form.full_name} onClick={() => invite.mutate()}>{invite.isPending ? 'Adding…' : 'Add member'}</button>
            {temp && <Alert tone="info"><span className="break-all">Give {temp.email} this one-time password. It is shown once and must be changed at first sign-in: <b>{temp.password}</b></span></Alert>}
          </Card>
          <Card title="Team">
            <ul className="divide-y divide-line">{d.admins.map((a) => (
              <li key={a.id} className="py-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span><b className="text-strong">{a.full_name}</b> <span className="text-muted">{a.email}</span> {a.permissions === null && <Badge tone="blue">Everything</Badge>}</span>
                  <button className="btn-secondary" onClick={() => { setEditing(editing === a.id ? null : a.id); setPicked(a.permissions ?? Object.keys(d.permissions)) }}>Change permissions</button>
                </div>
                {editing === a.id && (
                  <div className="mt-3 space-y-1.5">
                    {Object.entries(d.permissions).map(([k, label]) => (
                      <label key={k} className="flex items-start gap-2"><input type="checkbox" checked={picked.includes(k)} onChange={(e) => setPicked(e.target.checked ? [...picked, k] : picked.filter((x) => x !== k))} /><span>{label}</span></label>))}
                    <div className="flex gap-2 pt-2">
                      <button className="btn-primary" disabled={save.isPending} onClick={() => save.mutate({ user: a.id, permissions: picked.length === Object.keys(d.permissions).length ? null : picked })}>Save</button>
                      <button className="btn-secondary" onClick={() => setEditing(null)}>Cancel</button>
                    </div>
                  </div>)}
              </li>))}</ul>
          </Card>
        </div>
      )}
    </>
  )
}
