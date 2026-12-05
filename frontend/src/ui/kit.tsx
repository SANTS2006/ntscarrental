// Shared building blocks. Every screen is assembled from these so the product stays consistent.
import { useId, useState, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes, type Ref } from 'react'
import { AlertTriangle, CheckCircle2, Eye, EyeOff, Info, Search } from 'lucide-react'
import { words } from './format'

type FieldBase = { label: ReactNode; error?: string; hint?: ReactNode; className?: string }

function Frame({ label, error, hint, className = '', id, required, children }: FieldBase & { id: string; required?: boolean; children: ReactNode }) {
  return (
    <div className={`field ${className}`}>
      <label htmlFor={id} className="label">{label}{required && <span className="text-red-500"> *</span>}</label>
      {children}
      {hint && !error && <p className="mt-1 text-xs text-muted">{hint}</p>}
      {error && <p id={`${id}-error`} className="mt-1 text-xs font-medium text-red-600">{error}</p>}
    </div>
  )
}

/** A placeholder for fields that were not given one, worked out from the field's type and label. */
function hintFor(label: ReactNode, type = 'text', autoComplete = ''): string {
  if (type === 'email') return 'Enter your email'
  if (type === 'password') return autoComplete === 'new-password' ? 'At least 8 characters' : 'Enter password'
  if (type === 'tel' || autoComplete === 'tel') return '+232 76 000000'
  if (type === 'url') return 'https://example.com'
  if (type === 'number') return '0'
  if (typeof label !== 'string') return ''
  return `Enter ${label.replace(/^[A-Z](?=[a-z]*( |$))/, (c) => c.toLowerCase())}`
}

export function Field({ label, error, hint, className, icon, ref, ...props }: FieldBase & InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement>; icon?: ReactNode }) {
  const auto = useId()
  const id = props.id ?? auto
  const [shown, setShown] = useState(false)
  const password = props.type === 'password'
  return (
    <Frame label={label} error={error} hint={hint} className={className} id={id} required={props.required}>
      <div className="relative">
        <input {...props} placeholder={props.placeholder ?? hintFor(label, props.type, props.autoComplete)} ref={ref} id={id} type={password && shown ? 'text' : props.type} aria-invalid={!!error} aria-describedby={error ? `${id}-error` : undefined}
               className={`input ${icon ? '!pl-10' : ''} ${password ? '!pr-11' : ''}`} />
        {icon && <span className="field-icon">{icon}</span>}
        {password && (
          <button type="button" onClick={() => setShown(!shown)} aria-label={shown ? 'Hide password' : 'Show password'} className="absolute bottom-0 right-0 top-1.5 grid w-11 place-items-center text-muted transition hover:text-strong">
            {shown ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        )}
      </div>
    </Frame>
  )
}

export function Select({ label, error, hint, className, children, ref, ...props }: FieldBase & SelectHTMLAttributes<HTMLSelectElement> & { ref?: Ref<HTMLSelectElement> }) {
  const auto = useId()
  const id = props.id ?? auto
  return (
    <Frame label={label} error={error} hint={hint} className={className} id={id} required={props.required}>
      <select {...props} ref={ref} id={id} aria-invalid={!!error} className="input">{children}</select>
    </Frame>
  )
}

export function TextArea({ label, error, hint, className, ref, ...props }: FieldBase & TextareaHTMLAttributes<HTMLTextAreaElement> & { ref?: Ref<HTMLTextAreaElement> }) {
  const auto = useId()
  const id = props.id ?? auto
  return (
    <Frame label={label} error={error} hint={hint} className={className} id={id} required={props.required}>
      <textarea rows={3} {...props} placeholder={props.placeholder ?? hintFor(label)} ref={ref} id={id} aria-invalid={!!error} className="input" />
    </Frame>
  )
}

export function SearchBox({ value, onChange, placeholder, label }: { value: string; onChange: (v: string) => void; placeholder: string; label: string }) {
  return (
    <div className="relative min-w-0 flex-1 basis-full sm:max-w-sm sm:basis-64">
      <Search size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
      <input type="search" aria-label={label} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} className="input !mt-0 !pl-10" />
    </div>
  )
}

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && <p className="eyebrow mb-1">{eyebrow}</p>}
        <h1 className="display text-2xl text-strong sm:text-3xl">{title}</h1>
        <div className="lane mt-2.5 !w-10" />
        {description && <p className="mt-1.5 max-w-2xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function Card({ title, description, actions, children, className = '', flush }: { title?: ReactNode; description?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={`card overflow-hidden transition-shadow duration-300 hover:shadow-lift ${className}`}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
          <div>
            {title && <h2 className="text-[15px] font-semibold text-strong">{title}</h2>}
            {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={flush ? '' : 'p-5'}>{children}</div>
    </section>
  )
}

export function Stat({ label, value, hint, icon, tone = 'default' }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: 'default' | 'dark' }) {
  const dark = tone === 'dark'
  return (
    <div className={`tilt rounded-2xl border p-4 sm:p-5 ${dark ? 'night border-transparent text-white' : 'card'}`}>
      <div className="flex items-start justify-between gap-2">
        <p className={`eyebrow ${dark ? '!text-slate-300' : ''}`}>{label}</p>
        {icon && <span className={`grid size-9 shrink-0 place-items-center rounded-xl ${dark ? 'bg-white/10 text-white' : 'accent-text bg-mist'}`}>{icon}</span>}
      </div>
      <p className="display tabular mt-2 break-words text-xl sm:text-[26px]">{value}</p>
      {hint && <p className={`mt-1 text-xs ${dark ? 'text-slate-300' : 'text-muted'}`}>{hint}</p>}
    </div>
  )
}

export const StatGrid = ({ children }: { children: ReactNode }) => <div className="stagger grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">{children}</div>

const TONES = {
  green: 'bg-emerald-50 text-emerald-800 ring-emerald-600/20', blue: 'bg-signal-50 text-signal-700 ring-signal-500/20',
  amber: 'bg-amber-50 text-amber-800 ring-amber-600/25', red: 'bg-red-50 text-red-800 ring-red-600/20',
  grey: 'bg-hover text-soft ring-slate-500/20',
}
const STATUS_TONE: Record<string, keyof typeof TONES> = {
  available: 'green', active: 'green', confirmed: 'green', payment_confirmed: 'green', succeeded: 'green', completed: 'green', verified: 'green', paid: 'green', signed: 'green', approved: 'green', converted: 'green',
  rented: 'blue', in_progress: 'blue', awaiting_collection: 'blue', trial: 'blue', issued: 'blue', scheduled: 'blue', reviewing: 'blue', quoted: 'blue', new: 'blue', reserved: 'blue', processed: 'green',
  awaiting_payment: 'amber', payment_processing: 'amber', pending: 'amber', pending_confirmation: 'amber', requested: 'amber', draft: 'amber', awaiting_inspection: 'amber', maintenance: 'amber', returned: 'amber', inspection_completed: 'blue', open: 'amber', started: 'amber', invited: 'amber',
  failed: 'red', cancelled: 'red', rejected: 'red', damaged: 'red', suspended: 'red', expired: 'red', overdue: 'red',
}
export function Badge({ status, tone, children }: { status?: string; tone?: keyof typeof TONES; children?: ReactNode }) {
  const t = tone ?? STATUS_TONE[status ?? ''] ?? 'grey'
  return <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${TONES[t]}`}>{children ?? words(status)}</span>
}

export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-12 text-center">
      {icon && <span className="pop mb-3 grid size-14 place-items-center rounded-2xl border border-line bg-mist text-muted">{icon}</span>}
      <p className="font-semibold text-strong">{title}</p>
      {children && <p className="mt-1 max-w-sm text-sm text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function Alert({ tone = 'info', title, children }: { tone?: 'info' | 'success' | 'warning' | 'error'; title?: string; children?: ReactNode }) {
  const style = { info: 'border-signal-100 bg-signal-50 text-signal-700', success: 'border-emerald-200 bg-emerald-50 text-emerald-800', warning: 'border-amber-200 bg-amber-50 text-amber-900', error: 'border-red-200 bg-red-50 text-red-800' }[tone]
  const Icon = tone === 'success' ? CheckCircle2 : tone === 'info' ? Info : AlertTriangle
  return (
    <div role={tone === 'error' || tone === 'warning' ? 'alert' : 'status'} className={`flex gap-3 rounded-xl border px-4 py-3 text-sm ${style}`}>
      <Icon size={18} className="mt-0.5 shrink-0" />
      <div className="min-w-0">{title && <p className="font-semibold">{title}</p>}{children}</div>
    </div>
  )
}

export function Skeleton({ rows = 4, className = '' }: { rows?: number; className?: string }) {
  return (
    <div role="status" aria-label="Loading" className={`space-y-3 ${className}`}>
      {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton h-12" />)}
      <span className="sr-only">Loading…</span>
    </div>
  )
}

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: { value: T; label: string; count?: number }[]; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="flex max-w-full gap-1 overflow-x-auto rounded-xl border border-line bg-mist p-1">
      {items.map((t) => (
        <button key={t.value} role="tab" type="button" aria-selected={value === t.value} onClick={() => onChange(t.value)}
                className={`flex shrink-0 items-center gap-2 rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${value === t.value ? 'bg-surface text-strong shadow-sm' : 'text-muted hover:text-strong'}`}>
          {t.label}{t.count !== undefined && <span className="tabular rounded-full bg-hover px-1.5 text-[11px]">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (p: number) => void }) {
  if (total <= size) return null
  const pages = Math.ceil(total / size)
  return (
    <nav aria-label="Pagination" className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3 text-sm">
      <p className="tabular text-muted">{(page - 1) * size + 1}–{Math.min(page * size, total)} of {total}</p>
      <div className="flex items-center gap-2">
        <button type="button" className="btn-secondary btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <span className="tabular text-muted">Page {page} of {pages}</span>
        <button type="button" className="btn-secondary btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </nav>
  )
}
