// Display helpers. Money arrives from the server as a decimal string; it is only formatted here, never computed.

export const money = (value: string | number | null | undefined, currency?: string) => {
  if (value === null || value === undefined || value === '') return '—'
  const text = String(value)
  const [whole, fraction] = text.replace('-', '').split('.')
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const amount = `${text.startsWith('-') ? '−' : ''}${grouped}${fraction !== undefined ? `.${fraction}` : ''}`
  return currency ? `${currency} ${amount}` : amount
}

export const words = (value: string | null | undefined) => {
  if (!value) return '—'
  const text = value.replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export const date = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—'

export const dateTime = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'

export const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('') || '?'

export const ROLE_LABELS: Record<string, string> = {
  platform_admin: 'Platform administrator', company_admin: 'Company administrator', branch_manager: 'Branch manager',
  rental_agent: 'Rental agent', cashier: 'Cashier', fleet_officer: 'Fleet officer', accountant: 'Accountant',
  mechanic: 'Mechanic', customer: 'Customer',
}

/** White or near-black text, whichever reads better on a company's brand colour. */
export function inkOn(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? '')
  if (!m) return '#ffffff'
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.36 ? '#070b14' : '#ffffff'
}

/** Where a signed-in person's part of the system starts. */
export function systemPath(user: { role: string; tenant_slug: string | null }): string {
  if (user.role === 'platform_admin') return '/platform'
  return user.role === 'customer' ? `/rentals/${user.tenant_slug}/account` : '/company'
}
