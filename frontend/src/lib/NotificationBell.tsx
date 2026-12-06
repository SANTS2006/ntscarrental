import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api, getAccessToken, renewSession } from './api'
import { dateTime } from '../ui/format'
import { Empty } from '../ui/kit'

export interface Note { id: string; category: string; title: string; body: string; link: string; read_at: string | null; created_at: string }

// Screens whose data a live event can change.
const AFFECTED: Record<string, string[]> = {
  reservations: ['rental-board', 'me-resv', 'dashboard', 'resv-search', 'bookings'], requests: ['requests'], payments: ['payments', 'refunds', 'dashboard', 'me-receipts'],
  rentals: ['rental-board', 'vehicles', 'dashboard', 'bookings'], maintenance: ['jobs', 'reminders'], fleet: ['vehicles'], staff: ['staff'], customers: ['customers'],
}

/** Keeps a WebSocket open while mounted, reconnecting with backoff. Polling still covers a blocked socket. */
function useLiveNotifications(onNote: (n: Note) => void) {
  useEffect(() => {
    let socket: WebSocket | null = null
    let retry: ReturnType<typeof setTimeout> | undefined
    let delay = 1000
    let closed = false
    const connect = () => {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/notifications/`)
      socket.onopen = () => socket?.send(JSON.stringify({ type: 'auth', token: getAccessToken() }))
      socket.onmessage = (e) => {
        const message = JSON.parse(e.data)
        if (message.type === 'ready') delay = 1000
        if (message.type === 'notification') onNote(message.data)
      }
      socket.onclose = async (e) => {
        if (closed) return
        if (e.code === 4001) await renewSession() // the access token expired
        retry = setTimeout(connect, delay)
        delay = Math.min(delay * 2, 60_000)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      socket?.close()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
}

/** Opens a notification: marks it read, then follows its link if it points inside the app. */
export function useVisitNote() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const refresh = () => { qc.invalidateQueries({ queryKey: ['notes'] }); qc.invalidateQueries({ queryKey: ['notes-unread'] }) }
  const visit = async (n: Note) => {
    if (!n.read_at) await api(`/notifications/${n.id}/read/`, { method: 'POST' }).catch(() => undefined)
    refresh()
    if (n.link.startsWith('/') && !n.link.startsWith('//')) navigate(n.link)
  }
  const readAll = useMutation({ mutationFn: () => api('/notifications/read-all/', { method: 'POST' }), onSuccess: refresh })
  return { visit, readAll, refresh }
}

export function NoteList({ notes, onOpen }: { notes: Note[] | undefined; onOpen: (n: Note) => void }) {
  if (notes && notes.length === 0) return <Empty title="You're all caught up" icon={<Bell size={20} />}>New activity will appear here.</Empty>
  return (
    <ul className="divide-y divide-line">
      {notes?.map((n) => (
        <li key={n.id}>
          <button type="button" onClick={() => onOpen(n)} className="flex w-full gap-3 px-4 py-3 text-left text-sm transition hover:bg-mist">
            <span className="mt-1.5 size-2 shrink-0 rounded-full" style={{ background: n.read_at ? 'transparent' : 'var(--accent)' }} />
            <span className="min-w-0">
              <span className={`block ${n.read_at ? 'text-soft' : 'font-semibold text-strong'}`}>{n.title}</span>
              {n.body && <span className="block text-xs text-muted">{n.body}</span>}
              <span className="mt-0.5 block text-xs text-muted">{dateTime(n.created_at)}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export function NotificationBell({ allPath }: { allPath?: string }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [latest, setLatest] = useState('')
  const [place, setPlace] = useState<{ top: number; right: number; narrow: boolean }>({ top: 64, right: 12, narrow: true })
  const button = useRef<HTMLButtonElement>(null)
  const { visit, readAll, refresh } = useVisitNote()
  const unread = useQuery({ queryKey: ['notes-unread'], refetchInterval: 60_000, queryFn: () => api<{ unread: number }>('/notifications/unread-count/') })
  const list = useQuery({ queryKey: ['notes'], enabled: open, queryFn: () => api<{ results: Note[] }>('/notifications/') })
  useLiveNotifications((n) => {
    setLatest(n.title)
    setTimeout(() => setLatest(''), 6000)
    refresh()
    ;(AFFECTED[n.category] ?? []).forEach((key) => qc.invalidateQueries({ queryKey: [key] }))
  })
  useEffect(() => {
    if (!open) return
    const close = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [open])
  const toggle = () => {
    // Placed from where the bell actually is, so a header that blurs or moves never shifts the panel off screen.
    const r = button.current?.getBoundingClientRect()
    if (r) setPlace({ top: Math.round(r.bottom) + 8, right: Math.max(12, Math.round(window.innerWidth - r.right)), narrow: window.innerWidth < 640 })
    setOpen(!open)
  }
  const count = unread.data?.unread ?? 0
  const target = allPath ?? (window.location.pathname.startsWith('/company') ? '/company/notifications' : undefined)
  return (
    <div className="relative shrink-0">
      <button ref={button} type="button" aria-label={`Notifications, ${count} unread`} aria-expanded={open} onClick={toggle} className="icon-btn">
        <Bell size={19} />
        {count > 0 && <span className="tabular absolute right-0 top-0 min-w-4.5 rounded-full bg-red-600 px-1 text-center text-[10px] font-bold leading-4.5 text-white">{count > 99 ? '99+' : count}</span>}
      </button>
      {latest && !open && createPortal(<p role="status" className="rise fixed left-4 right-4 top-20 z-40 mx-auto max-w-sm rounded-xl bg-ink-900 p-3 text-sm text-white shadow-lift sm:left-auto sm:right-5 sm:mx-0">{latest}</p>, document.body)}
      {open && createPortal(
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} aria-hidden="true" />
          <div role="dialog" aria-label="Notifications" className="card fixed z-50 overflow-y-auto text-left text-body !shadow-lift"
               style={{ top: place.top, maxHeight: `calc(100dvh - ${place.top}px - 12px)`, ...(place.narrow ? { left: 12, right: 12 } : { right: place.right, width: 384 }) }}>
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <p className="text-sm font-semibold">Notifications</p>
              <button type="button" onClick={() => readAll.mutate()} className="link text-xs">Mark all read</button>
            </div>
            <NoteList notes={list.data?.results} onOpen={(n) => { setOpen(false); visit(n) }} />
            {target && <button type="button" onClick={() => { setOpen(false); navigate(target) }} className="link w-full border-t border-line py-2.5 text-center text-sm">See all and set preferences</button>}
          </div>
        </>,
        document.body,
      )}
    </div>
  )
}
