// Loading indicators built on the logo of whoever's system this is: the logo breathes inside a turning ring.
import { BrandMark } from './BrandMark'

export function LogoSpinner({ className = 'size-16' }: { className?: string }) {
  return (
    <span className={`logo-loader ${className}`} aria-hidden="true">
      <BrandMark className="logo-loader-mark" />
    </span>
  )
}

const VARIANTS = {
  full: { box: 'min-h-screen', logo: 'size-24', label: 'Loading…' },
  page: { box: 'min-h-[55vh]', logo: 'size-20', label: 'Loading…' },
  table: { box: 'py-12', logo: 'size-14', label: 'Loading records…' },
  block: { box: 'py-6', logo: 'size-12', label: 'Loading…' },
}

/** `full` before the app is ready, `page` for a whole screen, `table` for lists, `block` for a part of a screen. */
export function Loader({ variant = 'block', label, className = '' }: { variant?: keyof typeof VARIANTS; label?: string; className?: string }) {
  const v = VARIANTS[variant]
  return (
    <div role="status" className={`flex flex-col items-center justify-center gap-3 text-center ${v.box} ${className}`}>
      <LogoSpinner className={v.logo} />
      <span className="text-sm font-medium text-muted">{label ?? v.label}</span>
    </div>
  )
}

/** Covers the screen while the server ends the session, so nothing else can be clicked meanwhile. */
export function SigningOut() {
  return (
    <div role="alert" aria-busy="true" className="fixed inset-0 z-[100] grid place-items-center bg-ink-950/75 backdrop-blur-sm">
      <div className="pop flex flex-col items-center gap-4 text-center">
        <LogoSpinner className="size-24" />
        <p className="display text-lg text-white">Signing you out…</p>
        <span className="signout-bar" aria-hidden="true" />
      </div>
    </div>
  )
}
