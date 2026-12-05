// Shown while the platform administrator has maintenance mode on. The server refuses requests itself;
// this only explains why. Sign-in and the platform console stay reachable so it can be turned off.
import type { ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { Wrench } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { Seo, usePlatformPublic } from '../lib/site'
import { Empty } from './kit'

const OPEN = ['/login', '/change-password', '/forgot-password', '/platform', '/legal']

export function MaintenanceGate({ children }: { children: ReactNode }) {
  const platform = usePlatformPublic()
  const { user } = useAuth()
  const { pathname } = useLocation()
  if (!platform.data?.maintenance_mode || user?.role === 'platform_admin' || OPEN.some((p) => pathname.startsWith(p))) return children
  return (
    <main className="grid min-h-screen place-items-center bg-surface p-6">
      <Seo title="Under maintenance" noindex />
      <Empty icon={<Wrench size={22} />} title="Under maintenance">
        {platform.data.platform_name} is being worked on. Please try again shortly.
      </Empty>
    </main>
  )
}
