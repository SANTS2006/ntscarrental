// A customer's own review of a returned rental, and their support tickets.
import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Star } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { Alert, Card, Field, Select, TextArea } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'
import { Stars } from '../../ui/Stars'
import { TicketList } from '../shared/Tickets'
import type { Booking } from '../shared/types'

interface Review { id: string; rating: number; comment: string; reply: string }

export function BookingReview({ reservationId }: { reservationId: string }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [rating, setRating] = useState(0)
  const [comment, setComment] = useState('')
  const q = useQuery({ queryKey: ['my-review', reservationId], queryFn: () => api<{ results: Review[] }>(`/reviews/?reservation=${reservationId}`) })
  const send = useMutation({
    mutationFn: () => api('/reviews/', { method: 'POST', json: { reservation: reservationId, rating, comment: comment.trim() } }),
    onSuccess: () => { toast('Thank you for your review.'); qc.invalidateQueries({ queryKey: ['my-review', reservationId] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  if (q.isLoading) return null
  if (q.isError) return <Alert tone="error">{errorText(q.error)}</Alert>
  const mine = q.data?.results[0]
  if (mine) {
    return (
      <Card title="Your review">
        <Stars value={mine.rating} />
        {mine.comment && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-body">{mine.comment}</p>}
        {mine.reply && <p className="mt-3 rounded-lg border border-line bg-mist p-3 text-sm text-body"><b>Reply: </b>{mine.reply}</p>}
      </Card>
    )
  }
  const submit = (e: FormEvent) => { e.preventDefault(); if (rating) send.mutate() }
  return (
    <Card title="How was your rental?" description="Your first name and review are shown on the company's website.">
      <form onSubmit={submit} className="space-y-3">
        <fieldset>
          <legend className="text-sm font-medium text-strong">Rating</legend>
          <div className="mt-1 flex gap-1">
            {[1, 2, 3, 4, 5].map((n) => (
              <label key={n} className="cursor-pointer rounded p-1 focus-within:outline-2">
                <input type="radio" name="rating" className="sr-only" checked={rating === n} onChange={() => setRating(n)} />
                <span className="sr-only">{n} stars</span>
                <Star size={26} aria-hidden className={n <= rating ? 'fill-amber-400 text-amber-400' : 'text-slate-300'} />
              </label>
            ))}
          </div>
        </fieldset>
        <TextArea label="Comment (optional)" rows={3} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
        <button className="btn-primary" disabled={!rating || send.isPending}>{send.isPending ? 'Sending…' : 'Send review'}</button>
      </form>
    </Card>
  )
}

export function MyTickets() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [form, setForm] = useState({ subject: '', reservation: '', body: '' })
  const bookings = useQuery({ queryKey: ['me-resv', 'all'], queryFn: () => fetchAll<Booking>('/reservations/') })
  const send = useMutation({
    mutationFn: () => api('/support-tickets/', { method: 'POST', json: { ...form, reservation: form.reservation || null } }),
    onSuccess: () => { toast('Sent. You will be told when the company replies.'); setForm({ subject: '', reservation: '', body: '' }); qc.invalidateQueries({ queryKey: ['tickets'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }))
  const submit = (e: FormEvent) => { e.preventDefault(); send.mutate() }
  return (
    <>
      <Card title="Ask the company">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Subject" required maxLength={150} value={form.subject} onChange={set('subject')} />
          <Select label="About a booking (optional)" value={form.reservation} onChange={set('reservation')}>
            <option value="">No particular booking</option>
            {bookings.data?.results.map((b) => <option key={b.id} value={b.id}>{b.reference} · {b.vehicle_name}</option>)}
          </Select>
          <div className="sm:col-span-2"><TextArea label="Message" required rows={4} maxLength={3000} value={form.body} onChange={set('body')} /></div>
          <button className="btn-primary sm:col-span-2" disabled={send.isPending}>{send.isPending ? 'Sending…' : 'Send'}</button>
        </form>
      </Card>
      <Card title="Your tickets" flush><TicketList staff={false} /></Card>
    </>
  )
}
