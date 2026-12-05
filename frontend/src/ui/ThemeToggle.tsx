import { Moon, Sun } from 'lucide-react'
import { setTheme, useTheme } from '../lib/theme'

export function ThemeToggle({ className = '' }: { className?: string }) {
  const dark = useTheme() === 'dark'
  const label = dark ? 'Switch to light mode' : 'Switch to dark mode'
  return (
    <button type="button" onClick={() => setTheme(dark ? 'light' : 'dark')} aria-label={label} title={label} className={`icon-btn ${className}`}>
      {dark ? <Sun key="sun" size={19} className="pop" /> : <Moon key="moon" size={19} className="pop" />}
    </button>
  )
}
