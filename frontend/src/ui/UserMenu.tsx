// Profile icon with name and role; opens the account and sign-out menu.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, LogOut } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { Avatar } from './Avatar'
import { useFeedback } from './feedback'
import { ROLE_LABELS } from './format'

export interface MenuLink { to: string; label: string; icon: ReactNode }

const item = 'flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium text-soft transition hover:bg-hover hover:text-strong'

/** `wide` keeps the name and role hidden until very wide screens, for headers that are already full. */
export function UserMenu({ links, wide }: { links: MenuLink[]; wide?: boolean }) {
  const { user, logout } = useAuth()
  const { ask } = useFeedback()
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (e: Event) => { if (!root.current?.contains(e.target as Node)) setOpen(false) }
    const escape = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      root.current?.querySelector('button')?.focus()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  if (!user) return null
  const role = ROLE_LABELS[user.role] ?? user.role
  const signOut = async () => {
    setOpen(false)
    if (await ask({ title: 'Sign out?', confirmLabel: 'Sign out' })) await logout()
  }
  return (
    <div ref={root} className="relative shrink-0">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Account menu for ${user.full_name}`}
              className="flex items-center gap-2.5 rounded-xl py-1 pl-1 pr-1.5 text-left transition hover:bg-hover">
        <Avatar name={user.full_name} src={user.avatar_url} />
        <span className={`hidden min-w-0 leading-tight ${wide ? 'xl:block' : 'sm:block'}`}>
          <span className="block max-w-40 truncate text-sm font-semibold text-strong">{user.full_name}</span>
          <span className="block max-w-40 truncate text-xs text-muted">{role}</span>
        </span>
        <ChevronDown size={15} className={`hidden text-muted transition-transform sm:block ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="card pop absolute right-0 top-full z-40 mt-2 w-64 p-1.5 text-body !shadow-lift">
          <div className="border-b border-line px-3 pb-3 pt-2">
            <p className="truncate text-sm font-semibold text-strong">{user.full_name}</p>
            <p className="truncate text-xs text-muted">{role}</p>
            <p className="truncate text-xs text-muted">{user.email}</p>
          </div>
          <div className="pt-1.5">
            {links.map((l) => <Link key={l.to} to={l.to} onClick={() => setOpen(false)} className={item}>{l.icon}{l.label}</Link>)}
            <button type="button" onClick={signOut} className={`${item} !text-red-600`}><LogOut size={16} />Sign out</button>
          </div>
        </div>
      )}
    </div>
  )
}
