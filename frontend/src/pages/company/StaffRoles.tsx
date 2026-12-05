// Every role a staff member may switch between. Company administrators only; the server checks each rule.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { ROLE_LABELS } from '../../ui/format'
import { Modal, useFeedback } from '../../ui/feedback'

export interface HeldRole { role: string; branch: string | null; extra_permissions: string[] }
interface Member { id: string; full_name: string; role: string; branch: string | null; extra_permissions: string[]; other_roles: HeldRole[] }

export function StaffRoles({ member, roles, companyWide, table, branches, onClose }: {
  member: Member; roles: string[]; companyWide: Set<string>
  table?: { permissions: Record<string, string>; role_defaults: Record<string, string[]> }
  branches: { id: string; name: string; is_active: boolean }[]; onClose: () => void
}) {
  const { user, refreshUser } = useAuth()
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const self = member.id === user?.id
  const [chosen, setChosen] = useState<Record<string, HeldRole>>(() => Object.fromEntries(
    [{ role: member.role, branch: member.branch, extra_permissions: member.extra_permissions ?? [] }, ...member.other_roles].map((r) => [r.role, r])))
  const set = (role: string, change: Partial<HeldRole>) => setChosen((all) => ({ ...all, [role]: { ...all[role], ...change } }))
  const toggle = (role: string, on: boolean) => setChosen((all) => {
    const next = { ...all }
    if (on) next[role] = { role, branch: null, extra_permissions: [] }
    else delete next[role]
    return next
  })
  const list = Object.values(chosen)
  const missingBranch = list.some((r) => !companyWide.has(r.role) && !r.branch)
  const save = useMutation({
    mutationFn: () => api(`/staff/${member.id}/roles/`, { method: 'PUT', json: { roles: list } }),
    onSuccess: async () => {
      toast('Roles saved.')
      if (self) await refreshUser()
      qc.invalidateQueries({ queryKey: ['staff'] }); qc.invalidateQueries({ queryKey: ['branches'] })
      onClose()
    },
    onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal wide title={`Roles for ${member.full_name}`} description="With more than one, they switch between them from the account menu. Only the role in use grants anything." onClose={onClose}>
      <ul className="space-y-3">
        {roles.map((role) => {
          const entry = chosen[role]
          const locked = self && role === 'company_admin'
          const defaults = table?.role_defaults[role] ?? []
          return (
            <li key={role} className="rounded-xl border border-line p-3">
              <label className="check">
                <input type="checkbox" checked={!!entry} disabled={locked} onChange={(e) => toggle(role, e.target.checked)} />
                <span className="font-semibold text-strong">{ROLE_LABELS[role]}</span>
                {role === member.role && <span className="text-xs text-muted">in use now</span>}
              </label>
              {entry && !companyWide.has(role) && (
                <label className="mt-2 block">
                  <span className="label">Branch for this role</span>
                  <select className="input" value={entry.branch ?? ''} onChange={(e) => set(role, { branch: e.target.value || null })}>
                    <option value="">Select a branch</option>
                    {branches.filter((b) => b.is_active || b.id === entry.branch).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                  </select>
                </label>
              )}
              {entry && role !== 'company_admin' && (
                <details className="mt-2">
                  <summary className="cursor-pointer text-sm font-medium text-soft">Extra permissions while in this role ({entry.extra_permissions.length})</summary>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    {Object.entries(table?.permissions ?? {}).filter(([code]) => !defaults.includes(code)).map(([code, label]) => (
                      <label key={code} className="check">
                        <input type="checkbox" checked={entry.extra_permissions.includes(code)}
                               onChange={(e) => set(role, { extra_permissions: e.target.checked ? [...entry.extra_permissions, code] : entry.extra_permissions.filter((x) => x !== code) })} />
                        <span>{label}</span>
                      </label>
                    ))}
                  </div>
                </details>
              )}
            </li>
          )
        })}
      </ul>
      {missingBranch && <p className="mt-3 text-sm text-red-600">Choose a branch for every role that needs one.</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!list.length || missingBranch || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save roles'}</button>
      </div>
    </Modal>
  )
}
