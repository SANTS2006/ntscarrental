// A real colour picker: drag over the colour square, slide the hue, type a hex code or tap a ready-made colour.
import { useEffect, useRef, useState } from 'react'
import { useController, type Control, type FieldValues, type Path } from 'react-hook-form'

const clamp = (n: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, n))
type Hsv = [number, number, number] // hue 0-360, saturation 0-1, value 0-1

function hexToHsv(hex: string): Hsv | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim())
  if (!m) return null
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255)
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b)
  const h = d === 0 ? 0 : max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4
  return [h * 60, max === 0 ? 0 : d / max, max]
}
function hsvToHex([h, s, v]: Hsv): string {
  const f = (n: number) => { const k = (n + h / 60) % 6; return v - v * s * Math.max(0, Math.min(k, 4 - k, 1)) }
  return `#${[f(5), f(3), f(1)].map((c) => Math.round(c * 255).toString(16).padStart(2, '0')).join('')}`.toUpperCase()
}

const PRESETS = ['#1D4ED8', '#2563EB', '#0EA5E9', '#06B6D4', '#14B8A6', '#10B981', '#22C55E', '#84CC16', '#EAB308', '#F59E0B', '#F97316', '#EF4444', '#E11D48', '#EC4899', '#D946EF', '#8B5CF6', '#6366F1', '#0F172A', '#334155', '#78716C']

export function ColorPicker({ label, hint, value, onChange }: { label: string; hint?: string; value: string; onChange: (hex: string) => void }) {
  const [open, setOpen] = useState(false)
  const [hsv, setHsv] = useState<Hsv>(() => hexToHsv(value) ?? [220, 0.8, 0.85])
  const [text, setText] = useState(value)
  const area = useRef<HTMLDivElement>(null)
  // Follow changes that come from outside (a saved value arriving, a preset), but never fight the person dragging.
  useEffect(() => {
    const next = hexToHsv(value)
    if (next && hsvToHex(hsv) !== value.toUpperCase()) setHsv(next)
    setText(value)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])
  const set = (next: Hsv) => { setHsv(next); const hex = hsvToHex(next); setText(hex); onChange(hex) }
  const drag = (e: React.PointerEvent) => {
    const r = area.current!.getBoundingClientRect()
    set([hsv[0], clamp((e.clientX - r.left) / r.width), 1 - clamp((e.clientY - r.top) / r.height)])
  }
  const hex = hsvToHex(hsv)
  return (
    <div className="min-w-0">
      <span className="label">{label}</span>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="input mt-1.5 flex w-full items-center gap-3 text-left">
        <span className="size-7 shrink-0 rounded-lg border border-black/10 shadow-inner" style={{ background: hex }} />
        <span className="tabular font-mono text-sm">{value.toUpperCase()}</span>
        <span className="ml-auto text-xs text-muted">{open ? 'Close' : 'Change'}</span>
      </button>
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
      {open && (
        <div className="card mt-2 space-y-3 p-3">
          <div ref={area} role="slider" tabIndex={0} aria-label={`${label}: shade and brightness`} aria-valuetext={hex}
               onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); drag(e) }}
               onPointerMove={(e) => { if (e.buttons) drag(e) }}
               onKeyDown={(e) => {
                 const step = e.shiftKey ? 0.1 : 0.02
                 const moves: Record<string, Hsv> = { ArrowLeft: [hsv[0], clamp(hsv[1] - step), hsv[2]], ArrowRight: [hsv[0], clamp(hsv[1] + step), hsv[2]], ArrowUp: [hsv[0], hsv[1], clamp(hsv[2] + step)], ArrowDown: [hsv[0], hsv[1], clamp(hsv[2] - step)] }
                 if (moves[e.key]) { e.preventDefault(); set(moves[e.key]) }
               }}
               className="relative h-40 w-full cursor-crosshair touch-none rounded-xl"
               style={{ background: `linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, hsl(${hsv[0]} 100% 50%))` }}>
            <span className="pointer-events-none absolute size-5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white shadow-[0_0_0_1px_rgb(0_0_0/0.4)]" style={{ left: `${hsv[1] * 100}%`, top: `${(1 - hsv[2]) * 100}%`, background: hex }} />
          </div>
          <input type="range" min={0} max={360} value={Math.round(hsv[0])} aria-label={`${label}: hue`} onChange={(e) => set([Number(e.target.value), hsv[1] || 0.6, hsv[2] || 0.8])}
                 className="h-3 w-full cursor-pointer appearance-none rounded-full"
                 style={{ background: 'linear-gradient(to right,#f00,#ff0,#0f0,#0ff,#00f,#f0f,#f00)' }} />
          <div className="flex items-center gap-2">
            <input value={text} aria-label={`${label}: hex code`} maxLength={7} spellCheck={false}
                   onChange={(e) => { const t = e.target.value; setText(t); const next = hexToHsv(t); if (next) { setHsv(next); onChange(`#${t.replace('#', '')}`.toUpperCase()) } }}
                   className="input !mt-0 font-mono" placeholder="#1D4ED8" />
          </div>
          <div className="grid grid-cols-10 gap-1.5" role="group" aria-label="Ready-made colours">
            {PRESETS.map((c) => (
              <button key={c} type="button" aria-label={c} title={c} onClick={() => { const next = hexToHsv(c)!; setHsv(next); setText(c); onChange(c) }}
                      className={`aspect-square rounded-lg border transition hover:scale-110 ${c === hex ? 'border-strong ring-2 ring-offset-1' : 'border-black/10'}`} style={{ background: c }} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

/** The picker wired to a react-hook-form field. */
export function ColorField<T extends FieldValues>({ control, name, label, hint }: { control: Control<T>; name: Path<T>; label: string; hint?: string }) {
  const { field } = useController({ control, name })
  return <ColorPicker label={label} hint={hint} value={String(field.value ?? '#1D4ED8')} onChange={field.onChange} />
}
