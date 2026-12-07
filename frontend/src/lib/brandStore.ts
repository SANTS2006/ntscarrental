// Whose system this is. Inside a company's website and system everything shows the company's own name, logo and
// colours, and nothing of the platform's. The platform's own pages keep the platform's look.
import { useSyncExternalStore } from 'react'
import { inkOn } from '../ui/format'

export interface Brand { name: string; logo: string; icon: string; primary: string; secondary: string }
/** `brand` is null while a company's details are still loading: nothing of the platform is shown meanwhile. */
export interface BrandState { company: true; brand: Brand | null }

let state: BrandState | null = null
const listeners = new Set<() => void>()
export function setBrandState(next: BrandState | null) {
  state = next
  listeners.forEach((l) => l())
}
export const useBrandState = () => useSyncExternalStore((cb) => { listeners.add(cb); return () => { listeners.delete(cb) } }, () => state)

/** Pages that belong to a company, whatever has loaded so far. */
export const inCompanyArea = () => /^\/(rentals|company)(\/|$)/.test(window.location.pathname)

const initialOf = (name: string) => (name.trim()[0] ?? '?').toUpperCase()
const letterIcon = (b: Brand) =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><rect width='64' height='64' rx='14' fill='${b.primary}'/><text x='32' y='45' font-size='38' font-family='Arial,sans-serif' font-weight='700' text-anchor='middle' fill='${inkOn(b.primary)}'>${initialOf(b.name).replace(/[<>&'"]/g, '')}</text></svg>`)}`

/** Paints the whole page in a company's colours and name; returns a function that puts the platform's back. */
export function paintBrand(b: Brand): () => void {
  const root = document.documentElement
  const vars: Record<string, string> = { '--accent': b.primary, '--accent-ink': inkOn(b.primary), '--brand2': b.secondary, '--busy-logo': b.logo ? `url("${b.logo}")` : 'none' }
  const before = Object.keys(vars).map((k) => [k, root.style.getPropertyValue(k)] as const)
  root.classList.add('branded')
  Object.entries(vars).forEach(([k, v]) => root.style.setProperty(k, v))

  const undo: (() => void)[] = []
  const meta = (name: string, value: string) => {
    const el = document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)
    if (!el) return
    const old = el.content
    el.content = value
    undo.push(() => { el.content = old })
  }
  meta('theme-color', b.primary)
  meta('application-name', b.name)
  meta('apple-mobile-web-app-title', b.name)
  document.querySelectorAll<HTMLLinkElement>('link[rel="icon"], link[rel="apple-touch-icon"]').forEach((el) => {
    const old = el.href
    el.removeAttribute('sizes')
    el.href = el.rel === 'icon' ? (b.logo || letterIcon(b)) : (b.icon || letterIcon(b))
    if (el.rel === 'icon') el.type = ''
    undo.push(() => { el.href = old })
  })
  const manifest = document.querySelector<HTMLLinkElement>('link[rel="manifest"]')
  if (manifest && b.icon !== undefined) {
    const old = manifest.href
    manifest.href = `/api/v1/public/tenants/${encodeURIComponent(slugOf(b))}/manifest.webmanifest`
    undo.push(() => { manifest.href = old })
  }
  const title = document.title
  if (/NTS Car Rental System|NTS CAR RENTAL/i.test(title)) document.title = b.name

  return () => {
    root.classList.remove('branded')
    before.forEach(([k, v]) => (v ? root.style.setProperty(k, v) : root.style.removeProperty(k)))
    undo.forEach((u) => u())
  }
}

// The manifest is looked up by the company's address, which the brand carries in its icon or is given separately.
let currentSlug = ''
const slugOf = (_b: Brand) => currentSlug
export const rememberSlug = (slug: string) => { currentSlug = slug }
export const initialLetter = initialOf
