// Optional authenticator-app sign-in for staff and administrators. Every change is checked by the server.
import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { Alert, Card, Field } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'

interface Status { enabled: boolean; backup_codes_left: number }
const post = <T,>(path: string, json: object) => api<T>(`/auth/two-factor/${path}/`, { method: 'POST', json })

function BackupCodes({ codes, done }: { codes: string[]; done: () => void }) {
  return (
    <div className="space-y-3">
      <Alert tone="warning" title="Save these backup codes now">Each works once if you lose your phone. They are not shown again.</Alert>
      <ul className="grid grid-cols-2 gap-2 rounded-xl border border-line bg-mist p-4 font-mono text-sm text-strong">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
      <button type="button" className="btn-primary" onClick={done}>I have saved them</button>
    </div>
  )
}

export function TwoFactor() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const q = useQuery({ queryKey: ['two-factor'], queryFn: () => api<Status>('/auth/two-factor/') })
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null)
  const [codes, setCodes] = useState<string[]>([])
  const refresh = () => qc.invalidateQueries({ queryKey: ['two-factor'] })
  const fail = (e: unknown) => toast(errorText(e), 'error')
  const begin = useMutation({ mutationFn: () => post<{ secret: string; qr: string }>('setup', { password }), onSuccess: (d) => { setSetup(d); setPassword('') }, onError: fail })
  const enable = useMutation({
    mutationFn: () => post<{ backup_codes: string[] }>('enable', { code: code.trim() }),
    onSuccess: (d) => { setSetup(null); setCode(''); setCodes(d.backup_codes); toast('Two-factor sign-in is on.'); refresh() },
    onError: fail,
  })
  const change = async (what: 'disable' | 'backup-codes') => {
    const v = await ask({
      title: what === 'disable' ? 'Turn off two-factor sign-in?' : 'Replace your backup codes?',
      body: what === 'disable' ? 'Your password alone will be enough to sign in.' : 'The old codes stop working.',
      danger: what === 'disable', confirmLabel: what === 'disable' ? 'Turn off' : 'Replace codes',
      fields: [{ name: 'password', label: 'Your password', type: 'password', required: true }, { name: 'code', label: 'Code from your app, or a backup code', required: true }],
    })
    if (!v) return
    try {
      const d = await post<{ backup_codes?: string[] } | undefined>(what, v)
      toast(what === 'disable' ? 'Two-factor sign-in is off.' : 'New backup codes made.')
      setCodes(d?.backup_codes ?? [])
      refresh()
    } catch (e) {
      fail(e)
    }
  }
  const submit = (go: () => void) => (e: FormEvent) => { e.preventDefault(); go() }
  return (
    <Card title="Two-factor sign-in" description="Ask for a code from an authenticator app, such as Google Authenticator, after your password."
          actions={q.data && (
            <button type="button" role="switch" aria-checked={q.data.enabled} aria-label="Two-factor sign-in" disabled={begin.isPending}
                    onClick={() => (q.data.enabled ? change('disable') : document.getElementById('two-factor-password')?.focus())}
                    className="flex items-center gap-2 text-sm font-semibold text-strong">
              <span className={`relative h-6 w-11 rounded-full transition ${q.data.enabled ? 'bg-emerald-600' : 'bg-slate-400/50'}`}>
                <span className={`absolute left-0.5 top-0.5 size-5 rounded-full bg-white shadow transition-transform ${q.data.enabled ? 'translate-x-5' : ''}`} />
              </span>
              {q.data.enabled ? 'On' : 'Off'}
            </button>
          )}>
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {codes.length > 0 ? <BackupCodes codes={codes} done={() => setCodes([])} />
        : q.data?.enabled ? (
          <div className="space-y-3">
            <p className="text-sm text-soft">{q.data.backup_codes_left} backup code{q.data.backup_codes_left === 1 ? '' : 's'} left.</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn-secondary" onClick={() => change('backup-codes')}>New backup codes</button>
              <button type="button" className="btn-ghost !text-red-600" onClick={() => change('disable')}>Turn off</button>
            </div>
          </div>
        ) : setup ? (
          <form onSubmit={submit(() => enable.mutate())} className="space-y-4">
            <p className="text-sm text-soft">Scan this with your authenticator app, or type the key into it, then enter the code it shows.</p>
            <img src={setup.qr} alt="QR code for your authenticator app" className="size-52 rounded-xl border border-line bg-white p-2" />
            <p className="break-all font-mono text-sm text-strong">{setup.secret.match(/.{1,4}/g)?.join(' ')}</p>
            <Field label="6-digit code" required inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} />
            <div className="flex flex-wrap gap-2">
              <button className="btn-primary" disabled={enable.isPending}>{enable.isPending ? 'Checking…' : 'Turn on'}</button>
              <button type="button" className="btn-ghost" onClick={() => { setSetup(null); setCode('') }}>Cancel</button>
            </div>
          </form>
        ) : q.data && (
          <form onSubmit={submit(() => begin.mutate())} className="flex flex-wrap items-end gap-3">
            <p className="w-full text-sm text-soft">It is optional. To turn it on, enter your password.</p>
            <Field id="two-factor-password" label="Your password" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <button className="btn-primary" disabled={begin.isPending}>{begin.isPending ? 'Preparing…' : 'Set up'}</button>
          </form>
        )}
    </Card>
  )
}
