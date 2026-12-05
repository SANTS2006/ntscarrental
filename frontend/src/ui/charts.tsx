// Small SVG/CSS charts. Values are always printed as text too, so nothing depends on colour or hover.
import { useState } from 'react'
import { money } from './format'

export interface Point { label: string; value: string | number; note?: string }

export function BarList({ rows, currency, empty = 'No data for this period.' }: { rows: Point[]; currency?: string; empty?: string }) {
  if (!rows.length) return <p className="py-6 text-center text-sm text-muted">{empty}</p>
  const max = Math.max(1, ...rows.map((r) => Math.abs(Number(r.value))))
  return (
    <ul className="space-y-3.5">
      {rows.map((r, i) => {
        const n = Number(r.value)
        return (
          <li key={`${r.label}-${i}`}>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate font-medium text-strong">{r.label}{r.note && <span className="ml-2 text-xs font-normal text-muted">{r.note}</span>}</span>
              <span className="tabular shrink-0 text-soft">{currency ? money(r.value, currency) : money(r.value)}</span>
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-mist">
              <div className="bar-x h-full rounded-full transition-[width] duration-500" style={{ width: `${(Math.abs(n) / max) * 100}%`, background: n < 0 ? '#dc2626' : 'var(--accent)' }} />
            </div>
          </li>
        )
      })}
    </ul>
  )
}

/** Vertical bars for a series over time; hover or focus a bar to read it. */
export function ColumnChart({ rows, label }: { rows: Point[]; label: string }) {
  const [active, setActive] = useState<number | null>(null)
  if (!rows.length) return <p className="py-6 text-center text-sm text-muted">No data for this period.</p>
  const max = Math.max(1, ...rows.map((r) => Math.abs(Number(r.value))))
  const shown = rows[active ?? rows.length - 1]
  return (
    <figure aria-label={label}>
      <p className="mb-3 text-sm text-muted"><span className="display tabular mr-2 text-2xl text-strong">{money(shown.value)}</span>{shown.label}</p>
      <div className="flex h-44 items-end gap-1 sm:gap-2" onMouseLeave={() => setActive(null)}>
        {rows.map((r, i) => (
          <button key={r.label} type="button" onMouseEnter={() => setActive(i)} onFocus={() => setActive(i)} aria-label={`${r.label}: ${money(r.value)}`} className="group flex h-full min-w-0 flex-1 items-end">
            <span className="bar-y w-full rounded-t-md transition-all" style={{ height: `${Math.max(2, (Math.abs(Number(r.value)) / max) * 100)}%`, background: 'var(--accent)', opacity: active === null || active === i ? 1 : 0.35 }} />
          </button>
        ))}
      </div>
      <div className="mt-2 flex justify-between text-xs text-muted"><span>{rows[0].label}</span><span>{rows[rows.length - 1].label}</span></div>
    </figure>
  )
}

const RING = ['var(--accent)', '#10b981', '#f59e0b', '#8b5cf6', '#94a3b8']

export function Donut({ segments, caption }: { segments: { label: string; value: number }[]; caption: string }) {
  const total = segments.reduce((sum, s) => sum + s.value, 0)
  const shares = segments.map((s) => (total ? (s.value / total) * 100 : 0))
  return (
    <div className="flex flex-wrap items-center gap-6">
      <div className="relative size-36 shrink-0">
        <svg viewBox="0 0 42 42" className="size-full -rotate-90" aria-hidden="true">
          <circle cx="21" cy="21" r="15.915" fill="none" stroke="var(--color-hover)" strokeWidth="5" />
          {segments.map((s, i) => (
            <circle key={s.label} cx="21" cy="21" r="15.915" fill="none" stroke={RING[i % RING.length]} strokeWidth="5"
                    strokeDasharray={`${shares[i]} ${100 - shares[i]}`} strokeDashoffset={-shares.slice(0, i).reduce((a, b) => a + b, 0)} />
          ))}
        </svg>
        <div className="absolute inset-0 grid place-content-center text-center">
          <p className="display tabular text-2xl text-strong">{total}</p>
          <p className="eyebrow">{caption}</p>
        </div>
      </div>
      <ul className="min-w-40 flex-1 space-y-2 text-sm">
        {segments.map((s, i) => (
          <li key={s.label} className="flex items-center gap-2.5">
            <span className="size-2.5 rounded-full" style={{ background: RING[i % RING.length] }} />
            <span className="flex-1 text-soft">{s.label}</span>
            <span className="tabular font-semibold text-strong">{s.value}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
