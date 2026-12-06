// Feedback left on a website. The platform administrator reads the main website's and every company's;
// a company administrator reads only their own.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Navigate } from 'react-router-dom'
import { Inbox, Mail } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { type SiteFeedback } from '../../lib/siteFeedback'
import { dateTime } from '../../ui/format'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Alert, Badge, Card, Empty, PageHeader, Pager, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { Modal, useFeedback } from '../../ui/feedback'
import { Stars } from '../../ui/Stars'

type Tab = 'all' | 'unread' | 'platform' | 'companies'

export function FeedbackInboxPage() {
  const { user } = useAuth()
  if (user && user.role !== 'platform_admin' && user.role !== 'company_admin') return <Navigate to="/company" replace />
  return <FeedbackList platform={user?.role === 'platform_admin'} />
}

function FeedbackList({ platform }: { platform: boolean }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [tab, setTab] = useState<Tab>('all')
  const [open, setOpen] = useState<SiteFeedback | null>(null)
  const query = { all: '', unread: '?unread=true', platform: '?site=platform', companies: '?site=companies' }[tab]
  const list = usePage<SiteFeedback>(['site-feedback', 'page'], `/site-feedback/${query}`, { refetchInterval: 60_000 })
  const mark = useMutation({
    mutationFn: ({ id, read }: { id: string; read: boolean }) => api<SiteFeedback>(`/site-feedback/${id}/${read ? 'read' : 'unread'}/`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['site-feedback'] }),
    onError: (e) => toast(errorText(e), 'error'),
  })
  const view = (f: SiteFeedback) => {
    setOpen(f)
    if (!f.read_at) mark.mutate({ id: f.id, read: true })
  }
  const tabs = [{ value: 'all' as Tab, label: 'All' }, { value: 'unread' as Tab, label: 'Unread' },
    ...(platform ? [{ value: 'platform' as Tab, label: 'Main website' }, { value: 'companies' as Tab, label: 'Companies' }] : [])]

  return (
    <div className="space-y-4">
      <PageHeader title="Feedback" description={platform ? 'What visitors say about the main website and the company websites.' : 'What visitors say about your website.'} />
      <Tabs label="Filter feedback" value={tab} onChange={setTab} items={tabs} />
      <Card flush>
        {list.isLoading ? <Loader variant="table" />
          : list.isError ? <div className="p-4"><Alert tone="error">{errorText(list.error)}</Alert></div>
          : !list.rows?.length ? (
            <Empty icon={<Inbox size={22} />} title={tab === 'unread' ? 'No unread feedback' : 'No feedback yet'}>
              {tab === 'unread' ? 'You have read everything.' : 'Feedback from the website will appear here.'}
            </Empty>
          ) : (
            <ul className="divide-y divide-line">
              {list.rows.map((f) => (
                <li key={f.id}>
                  <button type="button" onClick={() => view(f)} className="block w-full px-5 py-4 text-left transition hover:bg-hover">
                    <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                      <span className="flex min-w-0 items-center gap-2">
                        <Stars value={f.rating} />
                        <span className={`truncate text-sm text-strong ${f.read_at ? 'font-medium' : 'font-bold'}`}>{f.name || 'Anonymous'}</span>
                        {!f.read_at && <Badge tone="blue">New</Badge>}
                      </span>
                      <span className="tabular text-xs text-muted">{dateTime(f.created_at)}</span>
                    </span>
                    {platform && <span className="mt-1 block text-xs font-semibold text-muted">{f.website}</span>}
                    <span className="mt-0.5 block truncate text-sm text-muted">{f.message}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        <Pager page={list.page} total={list.count} size={PAGE_SIZE} onPage={list.setPage} />
      </Card>

      {open && (
        <Modal title={<span className="flex items-center gap-2"><Stars value={open.rating} size={18} />{open.name || 'Anonymous'}</span>}
               description={`${open.website} · ${dateTime(open.created_at)}`} onClose={() => setOpen(null)} wide>
          {open.email && <a className="accent-text flex min-w-0 items-center gap-2 break-all text-sm font-medium" href={`mailto:${encodeURIComponent(open.email).replace('%40', '@')}`}><Mail size={15} className="shrink-0" />{open.email}</a>}
          <p className="mt-4 whitespace-pre-wrap break-words rounded-xl border border-line bg-mist p-4 text-sm text-body">{open.message}</p>
          <div className="mt-5 flex justify-end">
            <button type="button" className="btn-secondary" disabled={mark.isPending}
                    onClick={() => mark.mutate({ id: open.id, read: false }, { onSuccess: () => { setOpen(null); toast('Marked as unread') } })}>Mark as unread</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
