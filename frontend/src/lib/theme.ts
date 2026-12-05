// Light or dark. The choice is remembered on this device; until one is made the system setting is followed.
import { useSyncExternalStore } from 'react'

export type Theme = 'light' | 'dark'
const KEY = 'theme'
const listeners = new Set<() => void>()
const system = window.matchMedia('(prefers-color-scheme: dark)')

function stored(): Theme | null {
  try {
    const value = localStorage.getItem(KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    return null // storage can be blocked
  }
}

const current = (): Theme => (document.documentElement.classList.contains('dark') ? 'dark' : 'light')

function apply(theme: Theme) {
  document.documentElement.classList.toggle('dark', theme === 'dark')
  listeners.forEach((notify) => notify())
}

apply(stored() ?? (system.matches ? 'dark' : 'light')) // before the first render, to avoid a flash
system.addEventListener('change', (e) => { if (!stored()) apply(e.matches ? 'dark' : 'light') })
window.addEventListener('storage', (e) => { if (e.key === KEY) apply(stored() ?? 'light') })

export function setTheme(theme: Theme) {
  try { localStorage.setItem(KEY, theme) } catch { /* the choice just is not remembered */ }
  apply(theme)
}

export function useTheme(): Theme {
  return useSyncExternalStore((notify) => { listeners.add(notify); return () => listeners.delete(notify) }, current)
}
