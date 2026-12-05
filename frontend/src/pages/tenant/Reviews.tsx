// Published customer reviews on a company's website. Nothing is shown until there is at least one.
import { useQuery } from '@tanstack/react-query'
import { api } from '../../lib/api'
import { date } from '../../ui/format'
import { Stars } from '../../ui/Stars'

interface Published { count: number; average: number | null; results: { id: string; name: string; vehicle: string; rating: number; comment: string; reply: string; created_at: string }[] }

export function CustomerReviews({ slug, company }: { slug: string; company: string }) {
  const q = useQuery({ queryKey: ['public-reviews', slug], queryFn: () => api<Published>(`/public/tenants/${slug}/reviews/`), staleTime: 300_000 })
  if (!q.data?.count || q.data.average === null) return null
  return (
    <section className="wrap py-12">
      <h2 className="display text-2xl text-strong">What customers say</h2>
      <p className="mt-2 flex items-center gap-2 text-sm text-muted"><Stars value={q.data.average} />{q.data.average} from {q.data.count} review{q.data.count > 1 ? 's' : ''}</p>
      <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {q.data.results.slice(0, 6).map((r) => (
          <li key={r.id} className="card p-5">
            <Stars value={r.rating} />
            {r.comment && <p className="mt-3 break-words text-sm text-body">{r.comment}</p>}
            <p className="mt-3 text-xs text-muted">{r.name} · {r.vehicle} · {date(r.created_at)}</p>
            {r.reply && <p className="mt-3 break-words border-t border-line pt-3 text-sm text-soft"><b>{company}: </b>{r.reply}</p>}
          </li>
        ))}
      </ul>
    </section>
  )
}
