// Support tickets, for the customer who opened them and the company's staff. The server limits who sees which.
import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MessageSquare } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { dateTime } from '../../ui/format'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Alert, Badge, Empty, Pager, TextArea } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'

export interface Ticket {
  id: string; reference: string; subject: string; status: 'open' | 'answered' | 'closed'; customer_name: string
  reservation_reference: string | null; created_at: string; updated_at: string
}
interface Thread extends Ticket { messages: { id: string; author_name: string; from_staff: boolean; body: string; created_at: string }[] }

const TONE = { open: 'amber', answered: 'blue', closed: 'grey' } as const
const label = (t: Ticket, staff: boolean) =>
  t.status === 'closed' ? 'Closed' : t.status === 'answered' ? (staff ? 'Answered' : 'New reply') : (staff ? 'Needs a reply' : 'Waiting for a reply')

function Conversation({ ticket, staff, onClose }: { ticket: Ticket; staff: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [body, setBody] = useState('')
  const q = useQuery({ queryKey: ['ticket', ticket.id], queryFn: () => api<Thread>(`/support-tickets/${ticket.id}/`) })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['ticket', ticket.id] }); qc.invalidateQueries({ queryKey: ['tickets'] }) }
  const reply = useMutation({
    mutationFn: () => api(`/support-tickets/${ticket.id}/reply/`, { method: 'POST', json: { body: body.trim() } }),
    onSuccess: () => { setBody(''); refresh() },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const close = useMutation({
    mutationFn: () => api(`/support-tickets/${ticket.id}/close/`, { method: 'POST' }),
    onSuccess: () => { toast('Ticket closed.'); refresh(); onClose() },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const send = (e: FormEvent) => { e.preventDefault(); if (body.trim()) reply.mutate() }
  return (
    <Modal wide title={ticket.subject} description={`${ticket.reference}${staff ? ` · ${ticket.customer_name}` : ''}${ticket.reservation_reference ? ` · booking ${ticket.reservation_reference}` : ''}`} onClose={onClose}>
      {q.isLoading && <Loader variant="block" />}
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      <ol className="space-y-3">
        {q.data?.messages.map((m) => (
          <li key={m.id} className={`rounded-xl border border-line p-3 ${m.from_staff ? 'bg-mist' : ''}`}>
            <p className="text-xs text-muted"><b className="text-strong">{m.author_name}</b>{m.from_staff ? ' (company)' : ''} · {dateTime(m.created_at)}</p>
            <p className="mt-1 whitespace-pre-wrap break-words text-sm text-body">{m.body}</p>
          </li>
        ))}
      </ol>
      <form onSubmit={send} className="mt-4 space-y-3">
        <TextArea label="Reply" required rows={3} maxLength={3000} value={body} onChange={(e) => setBody(e.target.value)} />
        <div className="flex flex-wrap justify-end gap-2">
          {q.data && q.data.status !== 'closed' && <button type="button" className="btn-secondary" disabled={close.isPending} onClick={() => close.mutate()}>Close ticket</button>}
          <button className="btn-primary" disabled={reply.isPending || !body.trim()}>{reply.isPending ? 'Sending…' : 'Send reply'}</button>
        </div>
      </form>
    </Modal>
  )
}

export function TicketList({ staff, status = '' }: { staff: boolean; status?: string }) {
  const [open, setOpen] = useState<Ticket | null>(null)
  const q = usePage<Ticket>(['tickets'], `/support-tickets/?status=${status}`, { refetchInterval: 60_000 })
  if (q.isLoading) return <Loader variant="table" />
  if (q.isError) return <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>
  return (
    <>
      {!q.rows?.length ? <Empty icon={<MessageSquare size={20} />} title="No tickets">{staff ? 'Customers’ questions will appear here.' : 'Questions you send will appear here.'}</Empty> : (
        <ul className="divide-y divide-line">
          {q.rows.map((t) => (
            <li key={t.id}>
              <button type="button" onClick={() => setOpen(t)} className="flex w-full flex-wrap items-center justify-between gap-3 px-5 py-4 text-left transition hover:bg-hover">
                <span className="min-w-0">
                  <span className="block truncate text-sm font-semibold text-strong">{t.subject}</span>
                  <span className="block text-xs text-muted">{t.reference}{staff && ` · ${t.customer_name}`} · {dateTime(t.updated_at)}</span>
                </span>
                <Badge tone={TONE[t.status]}>{label(t, staff)}</Badge>
              </button>
            </li>
          ))}
        </ul>
      )}
      <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      {open && <Conversation ticket={open} staff={staff} onClose={() => setOpen(null)} />}
    </>
  )
}
