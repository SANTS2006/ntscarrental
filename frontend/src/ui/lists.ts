// Pagination state for tables.
import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'

export const PAGE_SIZE = 25

/** One page of a server list. `path` carries the filters; changing them returns to page 1. */
export function usePage<T>(queryKey: unknown[], path: string, options: { enabled?: boolean; refetchInterval?: number | false } = {}) {
  const [state, setState] = useState({ path, page: 1 })
  const page = state.path === path ? state.page : 1
  const url = `${path}${path.includes('?') ? '&' : '?'}page=${page}`
  const q = useQuery({
    queryKey: [...queryKey, path, page],
    queryFn: () => api<{ count: number; results: T[] }>(url),
    placeholderData: keepPreviousData,
    ...options,
  })
  return { ...q, rows: q.data?.results, count: q.data?.count ?? 0, page, setPage: (p: number) => setState({ path, page: p }) }
}

/** Client-side paging for lists that are already fully loaded. `resetKey` is the active filter. */
export function useSlice<T>(rows: T[] | undefined, resetKey: string, size = PAGE_SIZE) {
  const [state, setState] = useState({ key: resetKey, page: 1 })
  const total = rows?.length ?? 0
  const wanted = state.key === resetKey ? state.page : 1
  const page = Math.min(wanted, Math.max(1, Math.ceil(total / size)))
  return { rows: rows?.slice((page - 1) * size, page * size), total, page, size, setPage: (p: number) => setState({ key: resetKey, page: p }) }
}
