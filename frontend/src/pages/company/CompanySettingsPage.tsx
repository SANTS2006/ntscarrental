// The company's rental rules. They apply to new bookings; existing ones keep the figures agreed at the time.
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Seo } from '../../lib/site'
import { MonimeForm } from '../../ui/MonimeForm'
import { Alert, Card, Field, PageHeader } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'

interface Rules {
  currency: string; timezone: string; tax_rate_percent: string; reservation_hold_minutes: number
  min_driver_age: number; late_grace_minutes: number; fuel_price_per_litre: string; booking_payment_percent: number
}

const ZONES: string[] = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []

export function CompanySettingsPage() {
  const { user } = useAuth()
  const { toast } = useFeedback()
  const qc = useQueryClient()
  const isAdmin = user?.role === 'company_admin'
  const q = useQuery({ queryKey: ['company-settings'], queryFn: () => api<Rules>('/company/settings/'), enabled: isAdmin })
  const f = useForm<Rules>({ values: q.data })
  const save = useMutation({
    mutationFn: (v: Rules) => api<Rules>('/company/settings/', { method: 'PATCH', json: v }),
    onSuccess: (data) => { toast('Rental settings saved.'); qc.setQueryData(['company-settings'], data) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  if (!isAdmin) return <Alert tone="warning">Only company administrators can change rental settings.</Alert>
  if (q.isError) return <Alert tone="error">{errorText(q.error)}</Alert>
  if (!q.data) return <Loader variant="page" />
  const number = { required: true, valueAsNumber: true }
  return (
    <>
      <Seo title="Rental settings" noindex />
      <PageHeader title="Rental settings" description="Used for new bookings. Existing bookings keep the figures they were made with." />
      <form onSubmit={f.handleSubmit((v) => save.mutate(v))} className="max-w-3xl space-y-5">
        <Card title="Money" description="The currency cannot be changed after your first booking, expense or salary.">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Currency" required maxLength={3} hint="Three letters, such as SLE or USD." {...f.register('currency', { required: true })} />
            <Field label="Tax rate (%)" type="number" step="0.01" min="0" max="100" required {...f.register('tax_rate_percent', { required: true })} />
            <Field label="Fuel price per litre" type="number" step="0.01" min="0" required hint="Used to charge for missing fuel at return." {...f.register('fuel_price_per_litre', { required: true })} />
            <Field label="Payment needed to confirm (%)" type="number" min="1" max="100" required hint="Share of rental plus deposit." {...f.register('booking_payment_percent', number)} />
          </div>
        </Card>
        <Card title="Bookings and returns">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Hold an unpaid booking for (minutes)" type="number" min="5" max="10080" required {...f.register('reservation_hold_minutes', number)} />
            <Field label="Minimum driver age" type="number" min="16" max="99" required {...f.register('min_driver_age', number)} />
            <Field label="Late return grace period (minutes)" type="number" min="0" max="1440" required {...f.register('late_grace_minutes', number)} />
            <Field label="Time zone" required list="time-zones" placeholder="Africa/Freetown" {...f.register('timezone', { required: true })} />
            <datalist id="time-zones">{ZONES.map((z) => <option key={z} value={z} />)}</datalist>
          </div>
        </Card>
        <div className="flex justify-end"><button disabled={save.isPending} className="btn-primary">{save.isPending ? 'Saving…' : 'Save settings'}</button></div>
      </form>
      <div className="mt-5"><Card title="Online payments (Monime)" description="Your own payment account: customers' online payments go to it. The secrets are encrypted and never shown again."><MonimeForm path="/monime/settings/" /></Card></div>
    </>
  )
}
