// Search for a page from the navigation bar. The results open in a panel over the page, not inside the bar.
// Press Ctrl+K (or Cmd+K) anywhere to open it.
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { CornerDownLeft, Search, X } from 'lucide-react'

export interface SearchPage { label: string; to: string; group?: string; keywords?: string }

export function NavSearch({ pages, light = false }: { pages: SearchPage[]; light?: boolean }) {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [term, setTerm] = useState('')
  const [at, setAt] = useState(0)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setOpen((o) => !o) }
    }
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  }, [])
  useEffect(() => {
    if (!open) return
    input.current?.focus()
    const prior = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prior }
  }, [open])

  const found = useMemo(() => {
    const words = term.toLowerCase().split(/\s+/).filter(Boolean)
    return pages.filter((p) => { const hay = `${p.label} ${p.group ?? ''} ${p.keywords ?? ''}`.toLowerCase(); return words.every((w) => hay.includes(w)) })
  }, [pages, term])
  const close = () => { setOpen(false); setTerm(''); setAt(0) }
  const go = (p: SearchPage) => { close(); navigate(p.to) }

  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-label="Search pages" title="Search pages (Ctrl+K)"
              className={light ? 'rounded-lg p-2 text-slate-300 hover:bg-white/10 hover:text-white' : 'icon-btn'}>
        <Search size={19} />
      </button>
      {open && createPortal(
        <div className="fixed inset-0 z-[60] flex items-start justify-center bg-ink-950/60 p-3 pt-[10vh] backdrop-blur-sm" onMouseDown={(e) => { if (e.target === e.currentTarget) close() }}>
          <div role="dialog" aria-label="Search pages" className="card pop w-full max-w-xl overflow-hidden text-left text-body !shadow-lift">
            <div className="flex items-center gap-3 border-b border-line px-4">
              <Search size={18} className="shrink-0 text-muted" />
              <input ref={input} value={term} onChange={(e) => { setTerm(e.target.value); setAt(0) }} placeholder="Search pages…" aria-label="Search pages"
                     className="h-14 min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-muted"
                     onKeyDown={(e) => {
                       if (e.key === 'Escape') close()
                       else if (e.key === 'ArrowDown') { e.preventDefault(); setAt((a) => Math.min(a + 1, found.length - 1)) }
                       else if (e.key === 'ArrowUp') { e.preventDefault(); setAt((a) => Math.max(a - 1, 0)) }
                       else if (e.key === 'Enter' && found[at]) { e.preventDefault(); go(found[at]) }
                     }} />
              <button type="button" onClick={close} aria-label="Close search" className="icon-btn"><X size={18} /></button>
            </div>
            <ul role="listbox" aria-label="Pages" className="max-h-[55vh] overflow-y-auto p-2">
              {found.length === 0 && <li className="px-3 py-8 text-center text-sm text-muted">No page matches “{term}”.</li>}
              {found.map((p, i) => (
                <li key={`${p.to}-${p.label}`} role="option" aria-selected={i === at}>
                  <button type="button" onClick={() => go(p)} onMouseMove={() => setAt(i)}
                          className={`flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-left text-sm ${i === at ? 'bg-hover text-strong' : 'text-soft'}`}>
                    <span className="min-w-0 truncate font-medium">{p.label}</span>
                    {p.group && <span className="shrink-0 text-xs text-muted">{p.group}</span>}
                    {i === at && <CornerDownLeft size={14} className="shrink-0 text-muted" />}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>, document.body)}
    </>
  )
}
