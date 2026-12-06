// Feedback visitors leave about a website. The server returns only what the signed-in administrator may read.
import { useQuery } from '@tanstack/react-query'
import { api } from './api'

export interface SiteFeedback {
  id: string
  website: string
  name: string
  email: string
  rating: number
  message: string
  read_at: string | null
  created_at: string
}

/** How much feedback is waiting, for the sidebar. */
export function useUnreadFeedback(enabled: boolean): number {
  const q = useQuery({
    queryKey: ['site-feedback', 'unread-count'],
    queryFn: () => api<{ count: number }>('/site-feedback/?unread=true'),
    enabled,
    refetchInterval: 60_000,
  })
  return enabled ? (q.data?.count ?? 0) : 0
}
