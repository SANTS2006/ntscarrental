// The API returns lists 25 at a time. Screens either fetch them page by page ("Show more") or, for short
// lists that fill drop-downs, fetch every page.
import { LogoSpinner } from '../ui/Loader'
import { useInfiniteQuery } from '@tanstack/react-query'
import { api } from './api'

interface ApiPage<T> {
  count: number
  next: string | null
  results: T[]
}

const MAX_PAGES = 40

/** `next` is a full URL; keep only the part after /api/v1 so the request goes through the normal client. */
function nextPath(next: string): string {
  const url = new URL(next, window.location.origin)
  return url.pathname.replace(/^\/api\/v1/, '') + url.search
}

export async function fetchAll<T>(path: string): Promise<ApiPage<T>> {
  let page = await api<ApiPage<T>>(path)
  const results = [...page.results]
  for (let n = 1; page.next && n < MAX_PAGES; n++) {
    page = await api<ApiPage<T>>(nextPath(page.next))
    results.push(...page.results)
  }
  return { count: page.count, next: page.next, results }
}

export function usePagedList<T>(queryKey: unknown[], path: string, options: { enabled?: boolean; refetchInterval?: number | false; retry?: boolean } = {}) {
  const query = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam }) => api<ApiPage<T>>(pageParam),
    initialPageParam: path,
    getNextPageParam: (last) => (last.next ? nextPath(last.next) : undefined),
    ...options,
  })
  const pages = query.data?.pages
  return {
    ...query,
    data: pages ? { count: pages[0].count, results: pages.flatMap((p) => p.results) } : undefined,
  }
}

export function ShowMore({ q }: { q: { hasNextPage: boolean; isFetchingNextPage: boolean; fetchNextPage: () => unknown; data?: { count: number; results: unknown[] } } }) {
  if (!q.hasNextPage || !q.data) return null
  return (
    <p className="p-3 text-center text-sm">
      <button type="button" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage} className="rounded-lg border border-edge px-4 py-2 disabled:opacity-50">
        {q.isFetchingNextPage ? <><LogoSpinner className="size-5" />Loading…</> : `Show more (${q.data.results.length} of ${q.data.count})`}
      </button>
    </p>
  )
}
