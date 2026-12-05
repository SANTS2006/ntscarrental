// Notification and account screens inside the staff and platform consoles.
import { PageHeader } from '../../ui/kit'
import { AccountSecurity } from './AccountSecurity'
import { NotificationCentre } from './Notifications'

export function ConsoleNotifications() {
  return <><PageHeader title="Notifications" /><NotificationCentre /></>
}

export function ConsoleAccount() {
  return <><PageHeader title="Account and security" /><AccountSecurity /></>
}
