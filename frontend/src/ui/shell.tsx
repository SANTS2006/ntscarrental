// The signed-in application frame: sidebar on desktop, slide-over drawer on phones and tablets.
import { Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { Globe, Menu, UserCog, X } from 'lucide-react'
import { NotificationBell } from '../lib/NotificationBell'
import { useAuth } from '../lib/auth'
import { BrandMark } from './BrandMark'
import { InstallApp } from './InstallApp'
import { NavSearch, type SearchPage } from './NavSearch'
import { EditableAvatar } from './Avatar'
import { ROLE_LABELS } from './format'
import { ThemeToggle } from './ThemeToggle'
import { UserMenu } from './UserMenu'
import { Loader } from './Loader'

export interface NavItem { to: string; label: string; icon: ReactNode; end?: boolean; show?: boolean; count?: number }
export interface NavGroup { title: string; items: NavItem[] }

function Sidebar({ groups, brand, home, onNavigate }: { groups: NavGroup[]; brand: string; home: string; onNavigate: () => void }) {
  const { user } = useAuth()
  return (
    <div className="night flex h-full flex-col border-r border-white/5 text-slate-300">
      <Link to={home} onClick={onNavigate} className="flex items-center gap-3 px-5 py-5">
        <BrandMark className="size-10 shrink-0 rounded-xl" />
        <span className="display truncate text-base text-white">{brand}</span>
      </Link>
      <nav aria-label="Main" className="flex-1 space-y-6 overflow-y-auto px-3 pb-6">
        {groups.map((g) => {
          const items = g.items.filter((i) => i.show !== false)
          if (!items.length) return null
          return (
            <div key={g.title}>
              <p className="eyebrow px-3 pb-2 !text-slate-500">{g.title}</p>
              <ul className="space-y-0.5">
                {items.map((i) => (
                  <li key={i.to}>
                    <NavLink to={i.to} end={i.end} onClick={onNavigate}
                             className={({ isActive }) => `relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-all ${isActive ? 'bg-white/10 text-white before:absolute before:inset-y-2 before:-left-3 before:w-[3px] before:rounded-r before:bg-[var(--accent)]' : 'hover:translate-x-0.5 hover:bg-white/5 hover:text-white'}`}>
                      <span className="shrink-0 opacity-80">{i.icon}</span>{i.label}
                      {!!i.count && <span className="tabular ml-auto rounded-full bg-white/15 px-2 text-xs font-bold text-white">{i.count > 99 ? '99+' : i.count}<span className="sr-only"> unread</span></span>}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          )
        })}
      </nav>
      <div className="px-4 pb-3 empty:hidden"><InstallApp className="btn-secondary btn-sm w-full" /></div>
      {user && (
        <div className="flex items-center gap-3 border-t border-white/10 px-4 py-4">
          <EditableAvatar />
          <div className="min-w-0 text-sm">
            <p className="truncate font-semibold text-white">{user.full_name}</p>
            <p className="truncate text-xs font-medium text-slate-300">{ROLE_LABELS[user.role] ?? user.role}</p>
            <p className="truncate text-xs text-slate-400" title={user.email}>{user.email}</p>
          </div>
        </div>
      )}
    </div>
  )
}

/** `website` is where the header button leads; `context` is handed to the pages. */
export function AppShell({ groups, brand, home, accountPath, website, notificationsPath, context, stacked }: {
  groups: NavGroup[]; brand: string; home: string; accountPath: string; website: string; notificationsPath?: string; context?: unknown; stacked?: boolean
}) {
  const { pathname } = useLocation()
  const [open, setOpen] = useState(false)
  const drawer = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = drawer.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  useEffect(() => { window.scrollTo({ top: 0 }) }, [pathname])
  const pages: SearchPage[] = [
    ...groups.flatMap((g) => g.items.filter((i) => i.show !== false).map((i) => ({ label: i.label, to: i.to, group: g.title }))),
    { label: 'My account', to: accountPath, group: 'Account' },
    { label: 'Go to website', to: website, group: 'Website' },
  ]
  const current = groups.flatMap((g) => g.items).find((i) => (i.end ? pathname === i.to : pathname.startsWith(i.to)))
  return (
    <div className="min-h-screen bg-mist lg:pl-64">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 lg:block"><Sidebar groups={groups} brand={brand} home={home} onNavigate={() => undefined} /></aside>
      <dialog ref={drawer} onClose={() => setOpen(false)} onClick={(e) => { if (e.target === drawer.current) setOpen(false) }}
              className="m-0 h-dvh max-h-none w-72 max-w-[85vw] border-0 p-0 backdrop:bg-ink-950/60 lg:hidden">
        <button type="button" onClick={() => setOpen(false)} aria-label="Close menu" className="absolute right-3 top-5 text-slate-300"><X size={20} /></button>
        <Sidebar groups={groups} brand={brand} home={home} onNavigate={() => setOpen(false)} />
      </dialog>
      <header className="sticky top-0 z-20 flex h-16 items-center gap-1 border-b border-line bg-surface/85 px-3 backdrop-blur-lg sm:gap-2 sm:px-6">
        <button type="button" onClick={() => setOpen(true)} aria-label="Open menu" className="btn-ghost btn-sm !px-2 lg:hidden"><Menu size={20} /></button>
        <p className="min-w-0 flex-1 truncate text-sm font-semibold text-strong">{current?.label ?? brand}</p>
        <Link to={website} aria-label="Go to website" title="Go to website" className="btn-secondary btn-sm shrink-0 !px-2.5 sm:!px-3">
          <Globe size={16} /><span className="hidden sm:inline">Go to website</span>
        </Link>
        <NavSearch pages={pages} />
        <ThemeToggle />
        <NotificationBell allPath={notificationsPath} />
        <UserMenu links={[{ to: accountPath, label: 'Account', icon: <UserCog size={16} /> }]} />
      </header>
      <main className="mx-auto w-[90%] py-4 sm:py-6 lg:py-8">
        <div key={pathname} className={`rise ${stacked ? 'space-y-5' : ''}`}><Suspense fallback={<Loader variant="page" />}><Outlet context={context} /></Suspense></div>
      </main>
    </div>
  )
}
