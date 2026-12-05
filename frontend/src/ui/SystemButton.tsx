// On the websites, signed-in people get one button back into the system. Nobody else sees it.
import { Link } from 'react-router-dom'
import { LayoutDashboard } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { systemPath } from './format'

export function SystemButton() {
  const { user } = useAuth()
  if (!user) return null
  return (
    <Link to={systemPath(user)} aria-label="Go to dashboard" title="Go to dashboard" className="btn-primary btn-sm shrink-0 !px-2.5 sm:!px-3">
      <LayoutDashboard size={16} /><span className="hidden sm:inline">Dashboard</span>
    </Link>
  )
}
