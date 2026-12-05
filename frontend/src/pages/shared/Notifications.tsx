// Full notification history and channel preferences, for staff and customers.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { NoteList, useVisitNote, type Note } from '../../lib/NotificationBell'
import { usePage, PAGE_SIZE } from '../../ui/lists'
import { Card, Pager, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Preference { category: string; label: string; in_app: boolean; email: boolean }

export function NotificationCentre() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [tab, setTab] = useState<'all' | 'settings'>('all')
  const notes = usePage<Note>(['notes', 'page'], '/notifications/')
  const prefs = useQuery({ queryKey: ['note-prefs'], enabled: tab === 'settings', queryFn: () => api<Preference[]>('/notifications/preferences/') })
  const { visit, readAll } = useVisitNote()
  const save = useMutation({
    mutationFn: (p: Preference) => api('/notifications/preferences/', { method: 'PUT', json: p }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['note-prefs'] }),
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs label="Notifications" value={tab} onChange={setTab} items={[{ value: 'all', label: 'Activity' }, { value: 'settings', label: 'Preferences' }]} />
        {tab === 'all' && <button type="button" className="btn-secondary btn-sm" onClick={() => readAll.mutate()}>Mark all read</button>}
      </div>
      {tab === 'all' ? (
        <Card flush>
          {notes.isLoading ? <Loader variant="table" /> : <NoteList notes={notes.rows} onOpen={visit} />}
          <Pager page={notes.page} total={notes.count} size={PAGE_SIZE} onPage={notes.setPage} />
        </Card>
      ) : (
        <Card title="How to reach you" description="Choose what appears in the app and what is also emailed." flush>
          {prefs.isLoading && <Loader variant="table" />}
          <ul className="divide-y divide-line">
            {prefs.data?.map((p) => (
              <li key={p.category} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-sm">
                <span className="font-medium text-strong">{p.label}</span>
                <span className="flex gap-5">
                  <label className="check"><input type="checkbox" checked={p.in_app} onChange={(e) => save.mutate({ ...p, in_app: e.target.checked })} />In app</label>
                  <label className="check"><input type="checkbox" checked={p.email} onChange={(e) => save.mutate({ ...p, email: e.target.checked })} />Email</label>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  )
}
