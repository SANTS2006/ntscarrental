// Dialogs and toasts. These replace the browser's alert/confirm/prompt with accessible, branded ones.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { AlertTriangle, CheckCircle2, X } from 'lucide-react'
import { Field, Select, TextArea } from './kit'

/** Open dialogs, newest last. A modal dialog covers the whole page, so toasts must be drawn inside it. */
const Stack = createContext<(dialog: HTMLElement) => () => void>(() => () => undefined)

/** A modal built on the native <dialog>, which traps focus and closes on Escape. */
export function Modal({ title, description, onClose, children, wide }: { title: ReactNode; description?: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  const register = useContext(Stack)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (!dialog.open) dialog.showModal()
    return register(dialog)
  }, [register])
  return (
    <dialog ref={ref} className={`modal ${wide ? 'modal-wide' : ''}`} onCancel={(e) => { e.preventDefault(); onClose() }}>
      <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b border-line bg-surface px-5 py-4">
        <div>
          <h2 className="display text-lg text-strong">{title}</h2>
          {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="btn-ghost btn-sm !px-2"><X size={18} /></button>
      </div>
      <div className="p-5">{children}</div>
    </dialog>
  )
}

export interface AskField {
  name: string
  label: string
  type?: 'text' | 'textarea' | 'select' | 'number' | 'password' | 'date'
  options?: [string, string][]
  required?: boolean
  placeholder?: string
  initial?: string
}
interface AskOptions {
  title: string
  body?: ReactNode
  fields?: AskField[]
  confirmLabel?: string
  danger?: boolean
}
type Ask = (options: AskOptions) => Promise<Record<string, string> | null>

interface Toast { id: number; text: string; error: boolean }
interface Feedback {
  /** Resolves with the field values when confirmed, or null when dismissed. */
  ask: Ask
  toast: (text: string, kind?: 'success' | 'error') => void
}

const Context = createContext<Feedback | null>(null)

function AskDialog({ options, done }: { options: AskOptions; done: (v: Record<string, string> | null) => void }) {
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries((options.fields ?? []).map((f) => [f.name, f.initial ?? ''])))
  const submit = (e: FormEvent) => {
    e.preventDefault()
    done(values)
  }
  return (
    <Modal title={options.title} onClose={() => done(null)}>
      <form onSubmit={submit} className="space-y-4">
        {options.body && <div className="text-sm text-soft">{options.body}</div>}
        {options.fields?.map((f, i) => {
          const common = { label: f.label, required: f.required, value: values[f.name], autoFocus: i === 0 }
          const set = (v: string) => setValues((all) => ({ ...all, [f.name]: v }))
          if (f.type === 'select') return <Select key={f.name} {...common} onChange={(e) => set(e.target.value)}>{f.options?.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
          if (f.type === 'textarea') return <TextArea key={f.name} {...common} placeholder={f.placeholder} onChange={(e) => set(e.target.value)} />
          return <Field key={f.name} {...common} type={f.type ?? 'text'} placeholder={f.placeholder} onChange={(e) => set(e.target.value)} />
        })}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <button type="button" className="btn-secondary" onClick={() => done(null)}>Cancel</button>
          <button className={options.danger ? 'btn-danger' : 'btn-primary'}>{options.confirmLabel ?? 'Confirm'}</button>
        </div>
      </form>
    </Modal>
  )
}

export function FeedbackProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState<{ id: number; options: AskOptions; resolve: (v: Record<string, string> | null) => void } | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])
  const next = useRef(0)
  const [dialogs, setDialogs] = useState<HTMLElement[]>([])
  const register = useCallback((dialog: HTMLElement) => {
    setDialogs((all) => [...all, dialog])
    return () => setDialogs((all) => all.filter((d) => d !== dialog))
  }, [])
  const ask = useCallback<Ask>((options) => new Promise((resolve) => setPending({ id: ++next.current, options, resolve })), [])
  const dismiss = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), [])
  const toast = useCallback<Feedback['toast']>((text, kind = 'success') => {
    const id = ++next.current
    setToasts((all) => [...all.slice(-3), { id, text, error: kind === 'error' }])
    setTimeout(() => dismiss(id), kind === 'error' ? 9000 : 5000)
  }, [dismiss])
  // The value must be stable or every consumer would re-render on each toast.
  const [value] = useState(() => ({ ask, toast }))
  return (
    <Context.Provider value={value}>
      <Stack.Provider value={register}>
        {children}
        {pending && <AskDialog key={pending.id} options={pending.options} done={(v) => { setPending(null); pending.resolve(v) }} />}
      </Stack.Provider>
      {createPortal(
        <div aria-live="polite" className="no-print pointer-events-none fixed inset-x-3 bottom-3 z-50 flex flex-col items-center gap-2 sm:inset-x-auto sm:right-5 sm:bottom-5 sm:items-end">
          {toasts.map((t) => (
            <div key={t.id} role={t.error ? 'alert' : 'status'} className="rise pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-xl border border-white/10 bg-ink-900 px-4 py-3 text-left text-sm text-white shadow-lift">
              {t.error ? <AlertTriangle size={18} className="mt-0.5 shrink-0 text-red-400" /> : <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-emerald-400" />}
              <span className="min-w-0 flex-1">{t.text}</span>
              <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-slate-400 hover:text-white"><X size={16} /></button>
            </div>
          ))}
        </div>,
        dialogs[dialogs.length - 1] ?? document.body,
      )}
    </Context.Provider>
  )
}

export function useFeedback() {
  const ctx = useContext(Context)
  if (!ctx) throw new Error('useFeedback must be used inside FeedbackProvider')
  return ctx
}
