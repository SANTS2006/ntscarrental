// A company administrator's own logo. It is sent to the server, which checks and resizes it.
import { useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ImageUp, Trash2 } from 'lucide-react'
import { api, errorText } from '../lib/api'
import { useFeedback } from './feedback'

export function LogoUpload({ logo, name }: { logo: string; name: string }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const input = useRef<HTMLInputElement>(null)
  const done = (message: string) => () => {
    toast(message)
    qc.invalidateQueries({ queryKey: ['company-site'] })
    qc.invalidateQueries({ queryKey: ['public-tenant'] })
  }
  const upload = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData()
      body.append('file', file)
      return api('/company/logo/', { method: 'POST', body })
    },
    onSuccess: done('Logo saved.'),
    onError: (e) => toast(errorText(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: () => api('/company/logo/', { method: 'DELETE' }),
    onSuccess: done('Logo removed.'),
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <div className="flex flex-wrap items-center gap-4">
      <span className="grid size-20 shrink-0 place-items-center overflow-hidden rounded-xl border border-line bg-white p-1">
        {logo ? <img src={logo} alt={`${name} logo`} className="size-full object-contain" /> : <span className="text-xs text-slate-500">No logo</span>}
      </span>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" aria-label="Choose a logo image"
             onChange={(e) => { const file = e.target.files?.[0]; if (file) upload.mutate(file); e.target.value = '' }} />
      <button type="button" className="btn-secondary btn-sm" disabled={upload.isPending} onClick={() => input.current?.click()}>
        <ImageUp size={14} />{upload.isPending ? 'Uploading…' : logo ? 'Change logo' : 'Upload logo'}
      </button>
      {logo && <button type="button" className="btn-ghost btn-sm" disabled={remove.isPending} onClick={() => remove.mutate()}><Trash2 size={14} />Remove</button>}
      <p className="w-full text-xs text-muted">PNG, JPEG or WebP, up to 5 MB.</p>
    </div>
  )
}
