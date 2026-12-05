// Messages left on a website's contact form. The server returns only the signed-in administrator's own website.
import { useQuery } from '@tanstack/react-query'
import { api } from './api'

export interface ContactMessage {
  id: string
  name: string
  email: string
  phone: string
  subject: string
  message: string
  read_at: string | null
  created_at: string
}

/** How many messages are waiting, for the sidebar. */
export function useUnreadMessages(enabled: boolean): number {
  const q = useQuery({
    queryKey: ['contact-messages', 'unread-count'],
    queryFn: () => api<{ count: number }>('/contact-messages/?unread=true'),
    enabled,
    refetchInterval: 60_000,
  })
  return enabled ? (q.data?.count ?? 0) : 0
}
