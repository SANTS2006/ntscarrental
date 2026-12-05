// The working screen for counter and yard staff: what is going out, coming back and waiting for inspection.
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ClipboardCheck, KeyRound, LogIn, Plus } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { date, dateTime } from '../../ui/format'
import { Alert, Badge, Card, Empty, PageHeader, Stat } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import type { Board, BoardRow } from './RentalsPage'

function List({ title, rows, when }: { title: string; rows: BoardRow[]; when: 'start_at' | 'end_at' }) {
  return (
    <Card title={title} actions={<Link to="/company/rentals" className="link text-sm">Open</Link>} flush>
      {rows.length === 0 ? <Empty title="Nothing waiting" /> : (
        <ul className="divide-y divide-line">
          {rows.slice(0, 8).map((r) => {
            const overdue = when === 'end_at' && new Date(r.end_at) < new Date()
            return (
              <li key={r.id} className="px-5 py-3 text-sm">
                <div className="flex items-center justify-between gap-2"><span className="font-semibold text-strong">{r.vehicle}</span>{overdue && <Badge status="overdue" />}</div>
                <p className="text-muted">{r.customer} · {r.reference}</p>
                <p className="text-xs text-slate-400">{dateTime(r[when])}</p>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

export function TodayPage() {
  const { user } = useAuth()
  const q = useQuery({ queryKey: ['rental-board'], queryFn: () => api<Board>('/rentals/board/'), refetchInterval: 60_000 })
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Alert tone="error">{errorText(q.error)}</Alert>
  const { collections, active, inspections } = q.data
  return (
    <div className="space-y-5">
      <PageHeader eyebrow={date(new Date().toISOString())} title="My work today" description={`Hello, ${user?.full_name.split(' ')[0]}. Here is what needs attention.`}
                  actions={user?.permissions.includes('reservations.manage') && <Link to="/company/bookings?new=1" className="btn-primary"><Plus size={16} />New booking</Link>} />
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat tone="dark" label="To hand over" value={collections.length} icon={<KeyRound size={18} />} />
        <Stat label="Out on rental" value={active.length} icon={<LogIn size={18} />} />
        <Stat label="To inspect" value={inspections.length} icon={<ClipboardCheck size={18} />} />
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <List title="Pickups" rows={collections} when="start_at" />
        <List title="Returns due" rows={[...active].sort((a, b) => a.end_at.localeCompare(b.end_at))} when="end_at" />
        <List title="Awaiting inspection" rows={inspections} when="end_at" />
      </div>
    </div>
  )
}
