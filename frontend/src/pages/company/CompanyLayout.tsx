import { Navigate, useLocation } from 'react-router-dom'
import { BarChart3, Building2, CalendarDays, Car, ClipboardCheck, CreditCard, Globe, Inbox, KeyRound, LayoutDashboard, QrCode, RotateCcw, Settings, ShieldAlert, Tag, UserCog, Users, Wallet, Wrench, BadgeDollarSign, Bell, Mail, History, ReceiptText, LifeBuoy, Star, ThumbsUp, Landmark } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { useUnreadMessages } from '../../lib/contactMessages'
import { useUnreadFeedback } from '../../lib/siteFeedback'
import { useCompanyBrand } from '../../lib/site'
import { signInPath } from '../../lib/auth'
import { AppShell, type NavGroup } from '../../ui/shell'

export function CompanyLayout() {
  const { user } = useAuth()
  const { pathname } = useLocation()
  useCompanyBrand(user?.tenant_slug)
  const site = useQuery({ queryKey: ['public-tenant', user?.tenant_slug], enabled: !!user?.tenant_slug, retry: false, queryFn: () => api<{ name: string }>(`/public/tenants/${user?.tenant_slug}/`) })
  const unread = useUnreadMessages(user?.role === 'company_admin' && !user.must_change_password)
  const unreadFeedback = useUnreadFeedback(user?.role === 'company_admin' && !user.must_change_password)
  if (!user) return <Navigate to={signInPath()} replace />
  if (user.must_change_password) return <Navigate to="/change-password" replace />
  if (['customer', 'platform_admin'].includes(user.role)) return <Navigate to="/" replace />
  // These only decide what is shown. The server checks every permission on every request.
  const can = (p: string) => user.permissions.includes(p)
  const manager = user.role === 'company_admin' || user.role === 'branch_manager'
  const dashboard = user.role === 'cashier' || can('reports.view')
  const icon = (I: typeof Car) => <I size={17} />
  const groups: NavGroup[] = [
    { title: 'Overview', items: [
      { to: '/company/dashboard', label: 'Dashboard', icon: icon(LayoutDashboard), show: dashboard },
      { to: '/company/today', label: 'My work today', icon: icon(ClipboardCheck), show: can('handover.process') },
      { to: '/company/reports', label: 'Reports', icon: icon(BarChart3), show: can('reports.view') },
    ] },
    { title: 'Bookings', items: [
      { to: '/company/bookings', label: 'Bookings', icon: icon(CalendarDays), show: can('reservations.view') },
      { to: '/company/rentals', label: 'Pickups and returns', icon: icon(KeyRound), show: can('handover.process') },
      { to: '/company/deposits', label: 'Deposits and damage', icon: icon(ShieldAlert), show: can('handover.process') },
      { to: '/company/requests', label: 'Requests', icon: icon(Inbox), show: can('reservations.view') },
      { to: '/company/customers', label: 'Customers', icon: icon(Users), show: can('customers.manage') },
      { to: '/company/support', label: 'Support tickets', icon: icon(LifeBuoy), show: can('support.manage') },
      { to: '/company/reviews', label: 'Reviews', icon: icon(Star), show: can('reviews.manage') },
    ] },
    { title: 'Fleet', items: [
      { to: '/company/vehicles', label: 'Vehicles', icon: icon(Car), show: can('vehicles.view') },
      { to: '/company/maintenance', label: 'Maintenance', icon: icon(Wrench), show: can('maintenance.manage') || can('expenses.manage') },
    ] },
    { title: 'Money', items: [
      { to: '/company/payments', label: 'Payments', icon: icon(CreditCard), show: can('payments.view') || can('payments.record') },
      { to: '/company/refunds', label: 'Refunds', icon: icon(RotateCcw), show: can('refunds.manage') || can('payments.record') },
      { to: '/company/withdrawals', label: 'Withdrawals', icon: icon(Landmark), show: can('withdrawals.manage') },
      { to: '/company/pricing', label: 'Pricing and extras', icon: icon(Tag), show: can('pricing.manage') },
      { to: '/company/payroll', label: 'Payroll', icon: icon(Wallet), show: can('payroll.manage') },
      { to: '/company/my-salary', label: 'My salary', icon: icon(BadgeDollarSign) },
    ] },
    { title: 'Company', items: [
      { to: '/company/branches', label: 'Branches', icon: icon(Building2), show: manager },
      { to: '/company/staff', label: 'Staff and roles', icon: icon(UserCog), show: can('staff.manage') },
      { to: '/company/services', label: 'Services and QR', icon: icon(QrCode), show: can('reservations.view') },
      { to: '/company/settings', label: 'Rental settings', icon: icon(Settings), show: user.role === 'company_admin' },
      { to: '/company/site', label: 'Website settings', icon: icon(Globe), show: user.role === 'company_admin' },
      { to: '/company/messages', label: 'Messages', icon: icon(Mail), show: user.role === 'company_admin', count: unread },
      { to: '/company/feedback', label: 'Website feedback', icon: icon(ThumbsUp), show: user.role === 'company_admin', count: unreadFeedback },
      { to: '/company/billing', label: 'Plan and billing', icon: icon(ReceiptText), show: user.role === 'company_admin' },
      { to: '/company/audit', label: 'Audit log', icon: icon(History), show: user.role === 'company_admin' },
      { to: '/company/notifications', label: 'Notifications', icon: icon(Bell) },
    ] },
  ]
  // Suspended for an unpaid plan: the administrator can only reach billing, to pay.
  if (user.billing_only && pathname !== '/company/billing') return <Navigate to="/company/billing" replace />
  // A screen the role in use is not offered is not opened by typing its address either.
  const here = groups.flatMap((g) => g.items).find((i) => pathname === i.to || pathname.startsWith(`${i.to}/`))
  if (here?.show === false) return <Navigate to="/company" replace />
  return <AppShell key={user.role} groups={groups} brand={site.data?.name ?? 'Company console'} home="/company" accountPath="/company/account" website={`/rentals/${user.tenant_slug}`} />
}

/** Landing page for /company: send each role to the first section it can use. */
export function CompanyHome() {
  const { user } = useAuth()
  const can = (p: string) => user?.permissions.includes(p)
  if (user?.role === 'cashier' || can('reports.view')) return <Navigate to="dashboard" replace />
  return <Navigate to={can('handover.process') ? 'today' : can('vehicles.view') ? 'vehicles' : 'my-salary'} replace />
}
