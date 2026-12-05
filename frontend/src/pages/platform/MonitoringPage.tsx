// How the system is doing: API request counts and the errors it has recorded. No user data is shown or kept.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2 } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { ColumnChart } from '../../ui/charts'
import { date, dateTime } from '../../ui/format'
import { Alert, Badge, Card, Empty, PageHeader, Stat, StatGrid } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Summary { requests: number; failed: number; refused: number; average_ms: number; slowest_ms: number }
interface ErrorRow { id: number; kind: string; source: string; location: string; method: string; path: string; trace: string; count: number; first_seen: string; last_seen: string; resolved: boolean }
interface Monitoring { last_24_hours: Summary; last_7_days: Summary; daily: { day: string; requests: number }[]; errors: ErrorRow[] }

export function MonitoringPage() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const q = useQuery({ queryKey: ['monitoring'], queryFn: () => api<Monitoring>('/platform/monitoring/'), refetchInterval: 60_000 })
  const resolve = useMutation({
    mutationFn: (id: number) => api(`/platform/monitoring/errors/${id}/resolve/`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['monitoring'] }),
    onError: (e) => toast(errorText(e), 'error'),
  })
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Alert tone="error">{errorText(q.error)}</Alert>
  const day = q.data.last_24_hours
  return (
    <div className="space-y-5">
      <PageHeader title="System health" description="API requests and recorded errors. Kept for 30 days." />
      <StatGrid>
        <Stat label="Requests, 24 hours" value={day.requests} hint={`${q.data.last_7_days.requests} in 7 days`} />
        <Stat label="Failed, 24 hours" value={day.failed} hint={`${day.refused} refused`} />
        <Stat label="Average response" value={`${day.average_ms} ms`} />
        <Stat label="Slowest response" value={`${day.slowest_ms} ms`} />
      </StatGrid>
      <Card title="Requests per day"><ColumnChart label="Requests per day" rows={q.data.daily.map((d) => ({ label: date(d.day), value: d.requests }))} /></Card>
      <Card title="Errors" description="Where something failed. The error message is not stored; see the server log for it." flush>
        {!q.data.errors.length ? <Empty icon={<CheckCircle2 size={20} />} title="No errors recorded" /> : (
          <ul className="divide-y divide-line">
            {q.data.errors.map((e) => (
              <li key={e.id} className="px-5 py-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex flex-wrap items-center gap-2"><b className="text-sm text-strong">{e.kind}</b><Badge tone={e.resolved ? 'grey' : 'red'}>{e.resolved ? 'Resolved' : 'Open'}</Badge><span className="tabular text-xs text-muted">{e.count} time{e.count === 1 ? '' : 's'}</span></span>
                  {!e.resolved && <button type="button" className="btn-ghost btn-sm" disabled={resolve.isPending} onClick={() => resolve.mutate(e.id)}>Mark resolved</button>}
                </div>
                <p className="mt-1 break-all text-sm text-body">{e.location}</p>
                <p className="break-all text-xs text-muted">{e.method} {e.path} · {e.source} · last {dateTime(e.last_seen)}</p>
                {e.trace && <details className="mt-2"><summary className="cursor-pointer text-xs text-muted">Where it happened</summary><pre className="mt-1 max-h-60 overflow-auto rounded-lg border border-line bg-mist p-3 text-xs text-body">{e.trace}</pre></details>}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}
