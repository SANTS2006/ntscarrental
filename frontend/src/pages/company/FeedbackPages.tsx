// Customer support tickets and reviews, for the company's staff.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Star } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { Seo } from '../../lib/site'
import { date } from '../../ui/format'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Alert, Badge, Card, Empty, PageHeader, Pager, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'
import { Stars } from '../../ui/Stars'
import { TicketList } from '../shared/Tickets'

export function CompanySupportPage() {
  const [status, setStatus] = useState('open')
  return (
    <div className="space-y-4">
      <Seo title="Support tickets" noindex />
      <PageHeader title="Support tickets" description="Questions from your customers." />
      <Tabs label="Filter tickets" value={status} onChange={setStatus} items={[{ value: 'open', label: 'Needs a reply' }, { value: 'answered', label: 'Answered' }, { value: 'closed', label: 'Closed' }, { value: '', label: 'All' }]} />
      <Card flush><TicketList staff status={status} /></Card>
    </div>
  )
}

interface Review {
  id: string; reservation_reference: string; vehicle: string; customer_name: string; rating: number; comment: string
  is_published: boolean; reply: string; created_at: string
}

export function CompanyReviewsPage() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const q = usePage<Review>(['reviews'], '/reviews/')
  const act = useMutation({
    mutationFn: ({ id, action, body }: { id: string; action: string; body?: object }) => api(`/reviews/${id}/${action}/`, { method: 'POST', json: body ?? {} }),
    onSuccess: () => { toast('Review updated.'); qc.invalidateQueries({ queryKey: ['reviews'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const reply = async (r: Review) => {
    const v = await ask({ title: `Reply to ${r.customer_name}`, body: 'Your reply is shown on your website under the review.', confirmLabel: 'Save reply', fields: [{ name: 'reply', label: 'Reply', type: 'textarea', initial: r.reply }] })
    if (v) act.mutate({ id: r.id, action: 'reply', body: v })
  }
  return (
    <div className="space-y-4">
      <Seo title="Reviews" noindex />
      <PageHeader title="Reviews" description="From customers who have returned a vehicle. Published ones appear on your website." />
      <Card flush>
        {q.isLoading ? <Loader variant="table" />
          : q.isError ? <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>
          : !q.rows?.length ? <Empty icon={<Star size={20} />} title="No reviews yet" />
          : (
            <ul className="divide-y divide-line">
              {q.rows.map((r) => (
                <li key={r.id} className="px-5 py-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex flex-wrap items-center gap-2"><Stars value={r.rating} /><b className="text-sm text-strong">{r.customer_name}</b>{!r.is_published && <Badge tone="grey">Hidden</Badge>}</span>
                    <span className="text-xs text-muted">{r.vehicle} · {r.reservation_reference} · {date(r.created_at)}</span>
                  </div>
                  {r.comment && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-body">{r.comment}</p>}
                  {r.reply && <p className="mt-2 whitespace-pre-wrap break-words rounded-lg border border-line bg-mist p-3 text-sm text-body"><b>Your reply: </b>{r.reply}</p>}
                  <div className="mt-3 flex gap-2">
                    <button type="button" className="btn-secondary btn-sm" onClick={() => reply(r)}>{r.reply ? 'Edit reply' : 'Reply'}</button>
                    <button type="button" className="btn-ghost btn-sm" disabled={act.isPending} onClick={() => act.mutate({ id: r.id, action: r.is_published ? 'hide' : 'publish' })}>{r.is_published ? 'Hide from website' : 'Publish'}</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
    </div>
  )
}
