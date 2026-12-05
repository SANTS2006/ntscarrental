import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { DatabaseBackup, Download, RotateCcw, ShieldCheck } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { dateTime, words } from '../../ui/format'
import { Alert, Badge, Card, Field, PageHeader } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { DataTable } from '../../ui/table'

interface Backup { id: string; kind: string; status: string; database_engine: string; size_bytes: number | null; created_at: string; verified_at: string | null; error: string }
interface Restore { id: string; status: string; target_label: string; created_at: string; error: string }
interface Data { problems: string[]; retention_days: number; schedule_hours: number; restore_target_configured: boolean; backups: Backup[]; restores: Restore[] }
type Action = { backup: Backup; kind: 'download' | 'restore' }

const size = (b: number | null) => (b === null ? '—' : b > 1_048_576 ? `${(b / 1_048_576).toFixed(1)} MB` : `${Math.ceil(b / 1024)} KB`)

function Confirm({ action, onClose, onDone }: { action: Action; onClose: () => void; onDone: (m: string, ok: boolean) => void }) {
  const [password, setPassword] = useState('')
  const [phrase, setPhrase] = useState('')
  const [err, setErr] = useState('')
  const run = useMutation({
    mutationFn: async (): Promise<[string, boolean]> => {
      if (action.kind === 'download') {
        const r = await api<{ url: string }>(`/backups/${action.backup.id}/download/`, { method: 'POST', json: { password } })
        if (!r.url.startsWith('https://')) return ['Download failed: the storage did not return a secure link.', false]
        window.location.href = r.url
        return ['Download started. The file is encrypted.', true]
      }
      const r = await api<Restore>(`/backups/${action.backup.id}/restore/`, { method: 'POST', json: { password, confirmation: phrase } })
      return r.status === 'succeeded' ? [`Restored into ${r.target_label}. Check it before switching the application to it.`, true] : [`Restore failed: ${r.error}`, false]
    },
    onSuccess: ([m, ok]) => onDone(m, ok), onError: (e) => setErr(errorText(e)),
  })
  return (
    <Modal title={`${action.kind === 'download' ? 'Download' : 'Restore'} backup`} description={`Taken ${dateTime(action.backup.created_at)}`} onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); setErr(''); run.mutate() }} className="grid gap-4">
        {action.kind === 'restore' && <Alert tone="warning">This loads the backup into the separate recovery database, replacing what is there. The live database is not changed.</Alert>}
        <Field label="Your password" required type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        {action.kind === 'restore' && <Field label={`Type RESTORE ${action.backup.id.slice(0, 8)}`} required value={phrase} onChange={(e) => setPhrase(e.target.value)} />}
        {err && <Alert tone="error">{err}</Alert>}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button disabled={run.isPending} className="btn-danger">{run.isPending ? 'Working…' : 'Confirm'}</button>
        </div>
      </form>
    </Modal>
  )
}

export function BackupsPage() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [action, setAction] = useState<Action | null>(null)
  const allowed = !!user?.can_manage_backups
  const q = useQuery({ queryKey: ['backups'], enabled: allowed, refetchInterval: 10_000, queryFn: () => api<Data>('/backups/') })
  const done = (m: string, ok = true) => { toast(m, ok ? 'success' : 'error'); setAction(null); qc.invalidateQueries({ queryKey: ['backups'] }) }
  const onError = (e: unknown) => toast(errorText(e), 'error')
  const create = useMutation({ mutationFn: () => api<Backup>('/backups/', { method: 'POST' }), onSuccess: (b) => done(b.status === 'verified' ? 'Backup taken and verified.' : b.status === 'failed' ? `Backup failed: ${b.error}` : 'Backup started.', b.status !== 'failed'), onError })
  const verify = useMutation({ mutationFn: (id: string) => api<Backup>(`/backups/${id}/verify/`, { method: 'POST' }), onSuccess: (b) => done(b.status === 'verified' ? 'The stored backup is still good.' : `Verification failed: ${b.error}`, b.status === 'verified'), onError })

  if (!allowed) {
    return (
      <>
        <PageHeader title="Backups" />
        <Alert tone="warning" title="Backup access has not been granted to your account">Someone with server access can grant it with <code>python manage.py backup_access your@email</code>.</Alert>
      </>
    )
  }
  const d = q.data
  return (
    <div className="space-y-5">
      <PageHeader title="Backups and recovery" description={d && `Scheduled every ${d.schedule_hours} hours (needs the scheduler process) · kept ${d.retention_days} days · only “verified” backups can be relied on.`}
                  actions={<button type="button" onClick={() => create.mutate()} disabled={create.isPending || !d || d.problems.length > 0} className="btn-primary"><DatabaseBackup size={16} />{create.isPending ? 'Backing up…' : 'Back up now'}</button>} />
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {d && d.problems.length > 0 && <Alert tone="warning" title="Backups are not running"><ul>{d.problems.map((p) => <li key={p}>{p}</li>)}</ul></Alert>}
      <Card flush>
        <DataTable caption="Backups" rows={d?.backups} loading={q.isLoading} rowKey={(b) => b.id} empty={{ title: 'No backups yet', icon: <DatabaseBackup size={20} /> }}
          columns={[
            { header: 'Taken', cell: (b) => <span className="font-semibold text-strong">{dateTime(b.created_at)}</span> },
            { header: 'Type', cell: (b) => words(b.kind) },
            { header: 'Size', cell: (b) => size(b.size_bytes) },
            { header: 'Status', cell: (b) => <span><Badge status={b.status} />{b.error && <span className="block max-w-xs text-xs text-red-600">{b.error}</span>}</span> },
            { header: '', align: 'right', cell: (b) => b.status === 'verified' && (
              <span className="flex flex-wrap justify-end gap-2">
                <button type="button" className="btn-ghost btn-sm" onClick={() => verify.mutate(b.id)}><ShieldCheck size={14} />Re-verify</button>
                <button type="button" className="btn-secondary btn-sm" onClick={() => setAction({ backup: b, kind: 'download' })}><Download size={14} />Download</button>
                {d?.restore_target_configured && <button type="button" className="btn-ghost btn-sm" onClick={() => setAction({ backup: b, kind: 'restore' })}><RotateCcw size={14} />Restore</button>}
              </span>
            ) },
          ]} />
      </Card>
      {d && d.restores.length > 0 && (
        <Card title="Restore history" flush>
          <DataTable caption="Restores" rows={d.restores} rowKey={(r) => r.id} empty={{ title: 'None' }}
            columns={[
              { header: 'When', cell: (r) => dateTime(r.created_at) },
              { header: 'Target', cell: (r) => r.target_label },
              { header: 'Result', cell: (r) => <span><Badge status={r.status} />{r.error && <span className="block text-xs text-red-600">{r.error}</span>}</span> },
            ]} />
        </Card>
      )}
      {action && <Confirm action={action} onClose={() => setAction(null)} onDone={done} />}
    </div>
  )
}
