// The logo of whoever's system this is: a company's own logo (or its first letter) inside a company's area, and the
// platform's logo only on the platform's own pages. While a company's details load, nothing of the platform shows.
import { inCompanyArea, initialLetter, useBrandState } from '../lib/brandStore'
import { Mark } from './art'

export function BrandMark({ className = '' }: { className?: string }) {
  const s = useBrandState()
  if (!s && !inCompanyArea()) return <Mark className={className} />
  const b = s?.brand
  if (!b) return <span className={className} aria-hidden="true" />
  if (b.logo) return <img src={b.logo} alt="" className={`${className} bg-white object-contain`} />
  return <span className={`${className} grid place-items-center font-bold`} style={{ background: 'var(--accent)', color: 'var(--accent-ink)' }} aria-hidden="true">{initialLetter(b.name)}</span>
}
