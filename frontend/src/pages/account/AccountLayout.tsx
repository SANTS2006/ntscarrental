// The customer's side of the system. It has its own sidebar and none of the company website's navigation.
import { type CSSProperties } from 'react'
import { Navigate, useParams } from 'react-router-dom'
import { Bell, CalendarDays, FileText, Heart, LayoutGrid, LifeBuoy, Receipt, Settings } from 'lucide-react'
import { setTenantSlug } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Seo, useCompanyBrand, useTenantSite } from '../../lib/site'
import { inkOn, systemPath } from '../../ui/format'
import { Empty } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { AppShell, type NavGroup } from '../../ui/shell'

export function AccountLayout() {
  const { slug } = useParams()
  setTenantSlug(slug ?? null)
  const { user } = useAuth()
  const q = useTenantSite(slug)
  useCompanyBrand(slug)
  if (!user) return <Navigate to={`/rentals/${slug}/login`} replace />
  if (user.role !== 'customer') return <Navigate to={systemPath(user)} replace />
  if (user.tenant_slug !== slug) return <Navigate to={systemPath(user)} replace />
  if (q.isLoading) return <div className="mx-auto max-w-5xl p-8"><Loader variant="page" /></div>
  if (!q.data) return <main className="grid min-h-screen place-items-center"><Empty title="This company is not available." /></main>
  const t = q.data
  const base = `/rentals/${t.slug}/account`
  const style = { '--accent': t.primary_color, '--accent-ink': inkOn(t.primary_color), '--brand2': t.secondary_color } as CSSProperties
  const icon = (I: typeof Bell) => <I size={17} />
  const groups: NavGroup[] = [
    { title: 'Rentals', items: [
      { to: base, label: 'Overview', icon: icon(LayoutGrid), end: true },
      { to: `${base}/bookings`, label: 'My bookings', icon: icon(CalendarDays) },
      { to: `${base}/payments`, label: 'Payments', icon: icon(Receipt) },
      { to: `${base}/documents`, label: 'Documents', icon: icon(FileText) },
      { to: `${base}/saved`, label: 'Saved cars', icon: icon(Heart) },
    ] },
    { title: 'Account', items: [
      { to: `${base}/notifications`, label: 'Notifications', icon: icon(Bell) },
      { to: `${base}/settings`, label: 'Settings', icon: icon(Settings) },
      { to: `${base}/support`, label: 'Help and support', icon: icon(LifeBuoy) },
    ] },
  ]
  return (
    <div style={style}>
      <Seo title={`My account | ${t.name}`} noindex />
      <AppShell groups={groups} brand={t.name} home={base} accountPath={`${base}/settings`} website={`/rentals/${t.slug}`}
                notificationsPath={`${base}/notifications`} context={{ t }} stacked />
    </div>
  )
}
