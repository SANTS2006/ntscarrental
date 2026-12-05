import { Link, useOutletContext } from 'react-router-dom'
import type { TenantSiteData } from '../../lib/site'
import { Card, PageHeader } from '../../ui/kit'
import { Faqs } from '../central/CentralSite'
import { MyTickets } from './feedback'
import { AccountSecurity } from '../shared/AccountSecurity'
import { NotificationCentre } from '../shared/Notifications'
import { ContactCards, POLICIES } from '../tenant/TenantSite'

export function AccountNotifications() {
  return <><PageHeader title="Notifications" /><NotificationCentre /></>
}

export function AccountSettings() {
  return <><PageHeader title="Account settings" /><AccountSecurity /></>
}

/** The platform has no ticketing service yet, so support goes straight to the company. */
export function AccountSupport() {
  const { t } = useOutletContext<{ t: TenantSiteData }>()
  const base = `/rentals/${t.slug}`
  return (
    <>
      <PageHeader title="Help and support" description={`Send ${t.name} a question, or contact them directly.`} />
      <MyTickets />
      <ContactCards t={t} />
      {!!t.site.faqs.length && <Card title="Common questions"><Faqs items={t.site.faqs} /></Card>}
      <Card title="Policies">
        <ul className="grid gap-2 text-sm sm:grid-cols-2">{POLICIES.map(([k, title]) => <li key={k}><Link className="link" to={`${base}/policies/${k}`}>{title}</Link></li>)}</ul>
      </Card>
    </>
  )
}
