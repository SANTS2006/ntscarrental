// The inbox for a website's contact form, used by the platform and company administrators.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Navigate } from 'react-router-dom'
import { Inbox, Mail, Phone, Reply } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { type ContactMessage } from '../../lib/contactMessages'
import { dateTime } from '../../ui/format'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Alert, Badge, Card, Empty, PageHeader, Pager, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'

export function ContactMessagesPage() {
  const { user } = useAuth()
  // Only the website's own administrator has an inbox; the server refuses everyone else.
  if (user && user.role !== 'platform_admin' && user.role !== 'company_admin') return <Navigate to="/company" replace />
  return <Messages />
}

function Messages() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [tab, setTab] = useState<'all' | 'unread'>('all')
  const [open, setOpen] = useState<ContactMessage | null>(null)
  const list = usePage<ContactMessage>(['contact-messages', 'page'], tab === 'unread' ? '/contact-messages/?unread=true' : '/contact-messages/', { refetchInterval: 60_000 })
  const mark = useMutation({
    mutationFn: ({ id, read }: { id: string; read: boolean }) => api<ContactMessage>(`/contact-messages/${id}/${read ? 'read' : 'unread'}/`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['contact-messages'] }),
    onError: (e) => toast(errorText(e), 'error'),
  })
  // Encoded so an address cannot add its own headers to the reply; the @ stays readable for mail programs.
  const mailto = (email: string) => `mailto:${encodeURIComponent(email).replace('%40', '@')}`
  const view = (m: ContactMessage) => {
    setOpen(m)
    if (!m.read_at) mark.mutate({ id: m.id, read: true })
  }

  return (
    <div className="space-y-4">
      <PageHeader title="Website messages" description="Sent through the contact form on your website." />
      <Tabs label="Filter messages" value={tab} onChange={setTab} items={[{ value: 'all', label: 'All' }, { value: 'unread', label: 'Unread' }]} />
      <Card flush>
        {list.isLoading ? <Loader variant="table" />
          : list.isError ? <div className="p-4"><Alert tone="error">{errorText(list.error)}</Alert></div>
          : !list.rows?.length ? (
            <Empty icon={<Inbox size={22} />} title={tab === 'unread' ? 'No unread messages' : 'No messages yet'}>
              {tab === 'unread' ? 'You have read everything.' : 'Messages from your website will appear here.'}
            </Empty>
          ) : (
            <ul className="divide-y divide-line">
              {list.rows.map((m) => (
                <li key={m.id}>
                  <button type="button" onClick={() => view(m)} className="block w-full px-5 py-4 text-left transition hover:bg-hover">
                    <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                      <span className="flex min-w-0 items-center gap-2">
                        <span className={`truncate text-sm text-strong ${m.read_at ? 'font-medium' : 'font-bold'}`}>{m.name}</span>
                        {!m.read_at && <Badge tone="blue">New</Badge>}
                      </span>
                      <span className="tabular text-xs text-muted">{dateTime(m.created_at)}</span>
                    </span>
                    <span className={`mt-1 block truncate text-sm text-strong ${m.read_at ? '' : 'font-semibold'}`}>{m.subject}</span>
                    <span className="mt-0.5 block truncate text-sm text-muted">{m.message}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        <Pager page={list.page} total={list.count} size={PAGE_SIZE} onPage={list.setPage} />
      </Card>

      {open && (
        <Modal title={<span className="break-words">{open.subject}</span>} description={`From ${open.name} · ${dateTime(open.created_at)}`} onClose={() => setOpen(null)} wide>
          <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
            <a className="accent-text flex min-w-0 items-center gap-2 break-all font-medium" href={mailto(open.email)}><Mail size={15} className="shrink-0" />{open.email}</a>
            {open.phone && <a className="accent-text flex items-center gap-2 font-medium" href={`tel:${open.phone.replace(/[^+\d]/g, '')}`}><Phone size={15} />{open.phone}</a>}
          </div>
          <p className="mt-4 whitespace-pre-wrap break-words rounded-xl border border-line bg-mist p-4 text-sm text-body">{open.message}</p>
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <button type="button" className="btn-secondary" disabled={mark.isPending}
                    onClick={() => mark.mutate({ id: open.id, read: false }, { onSuccess: () => { setOpen(null); toast('Marked as unread') } })}>Mark as unread</button>
            <a className="btn-primary" href={`${mailto(open.email)}?subject=${encodeURIComponent(`Re: ${open.subject}`)}`}><Reply size={16} />Reply by email</a>
          </div>
        </Modal>
      )}
    </div>
  )
}
