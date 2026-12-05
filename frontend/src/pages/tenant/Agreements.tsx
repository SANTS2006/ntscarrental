import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Download, FileSignature } from 'lucide-react'
import { api, downloadFile, errorText } from '../../lib/api'
import { ShowMore, usePagedList } from '../../lib/paging'
import { Badge, Card, Empty, Field } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'

interface Agreement { id: string; number: string; reservation_reference: string; status: string }

/** The customer's rental agreements: download the PDF and sign electronically. */
export function Agreements({ reservation }: { reservation?: string }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [signing, setSigning] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [accept, setAccept] = useState(false)
  const q = usePagedList<Agreement>(['me-agreements'], '/rental-agreements/')
  const err = (e: unknown) => toast(errorText(e), 'error')
  const sign = useMutation({
    mutationFn: (id: string) => api(`/rental-agreements/${id}/sign/`, { method: 'POST', json: { typed_name: name, accept } }),
    onSuccess: () => { toast('Agreement signed.'); setSigning(null); setName(''); setAccept(false); qc.invalidateQueries({ queryKey: ['me-agreements'] }) },
    onError: err,
  })
  const rows = q.data?.results.filter((a) => !reservation || a.reservation_reference === reservation)
  return (
    <Card title="Rental agreements" flush>
      {rows?.length === 0 && <Empty icon={<FileSignature size={20} />} title="No agreements yet">Agreements appear here once a booking is confirmed.</Empty>}
      <ul className="divide-y divide-line">
        {rows?.map((a) => (
          <li key={a.id} className="px-5 py-4 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span><span className="font-semibold text-strong">{a.number}</span><span className="block text-xs text-muted">Booking {a.reservation_reference}</span></span>
              <span className="flex flex-wrap items-center gap-2">
                <Badge status={a.status} />
                <button type="button" className="btn-secondary btn-sm" onClick={() => downloadFile(`/rental-agreements/${a.id}/pdf/`, `${a.number}.pdf`).catch(err)}><Download size={14} />Read PDF</button>
                {a.status === 'issued' && <button type="button" className="btn-primary btn-sm" aria-expanded={signing === a.id} onClick={() => setSigning(signing === a.id ? null : a.id)}>Sign</button>}
              </span>
            </div>
            {signing === a.id && (
              <div className="mt-3 space-y-3 rounded-xl bg-mist p-4">
                <Field label="Type your full name to sign" value={name} onChange={(e) => setName(e.target.value)} />
                <label className="check"><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} />I have read the agreement and I accept it</label>
                <button type="button" disabled={!accept || name.trim().length < 3 || sign.isPending} onClick={() => sign.mutate(a.id)} className="btn-primary">Sign agreement</button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <ShowMore q={q} />
    </Card>
  )
}
