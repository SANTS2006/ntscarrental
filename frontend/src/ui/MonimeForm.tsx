// A company's own Monime space. The access token and webhook secret are write-only: the server never sends them back.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../lib/api'
import { date } from './format'
import { Alert, Field, Select } from './kit'
import { useFeedback } from './feedback'

interface Status { configured: boolean; space_id: string; has_access_token: boolean; has_webhook_secret: boolean; amount_unit: string; updated_at: string | null; rotated_at: string | null; webhook_url: string }

export function MonimeForm({ path }: { path: string }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const q = useQuery({ queryKey: ['monime', path], queryFn: () => api<Status>(path) })
  const [v, setV] = useState({ space_id: '', access_token: '', webhook_secret: '', amount_unit: 'minor' })
  const s = q.data
  const save = useMutation({
    mutationFn: () => api<Status>(path, { method: 'PUT', json: { ...v, space_id: v.space_id || s?.space_id, amount_unit: v.amount_unit || s?.amount_unit || 'minor' } }),
    onSuccess: () => { toast('Payment account saved. The secrets are stored encrypted.'); setV({ ...v, access_token: '', webhook_secret: '' }); qc.invalidateQueries({ queryKey: ['monime', path] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  return (
    <div className="space-y-4">
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {s && (
        <>
          <p className="text-sm text-muted">{s.configured ? `Connected to space ${s.space_id}. Last saved ${s.updated_at ? date(s.updated_at) : ''}${s.rotated_at ? `, credentials changed ${date(s.rotated_at)}` : ''}.` : 'Not set up yet: customers pay through the platform\'s default account until you add your own.'}</p>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Space ID" placeholder={s.space_id || 'Your Monime space id'} value={v.space_id} onChange={set('space_id')} />
            <Select label="Amount unit (as confirmed with Monime)" value={v.amount_unit} onChange={set('amount_unit')}><option value="minor">Minor units (cents)</option><option value="major">Major units</option></Select>
            <Field label="Access token" type="password" autoComplete="off" placeholder={s.has_access_token ? 'Saved. Enter a new one to replace it' : 'Paste the access token'} value={v.access_token} onChange={set('access_token')} />
            <Field label="Webhook secret" type="password" autoComplete="off" placeholder={s.has_webhook_secret ? 'Saved. Enter a new one to replace it' : 'Paste the webhook secret'} value={v.webhook_secret} onChange={set('webhook_secret')} />
          </div>
          <p className="break-all text-xs text-muted">Webhook address to give Monime: <b>{s.webhook_url}</b></p>
          <button type="button" className="btn-primary" disabled={save.isPending || (!s.configured && (!v.space_id || !v.access_token))} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save payment account'}</button>
        </>
      )}
    </div>
  )
}
