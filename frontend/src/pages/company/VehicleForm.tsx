import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { Alert, Field, Select, TextArea } from '../../ui/kit'
import { Modal } from '../../ui/feedback'
import type { Named } from '../shared/types'

export interface Img { id: string; url: string; is_primary: boolean; kind: string }
export type Vehicle = Record<string, unknown> & {
  id: string; name: string; registration_number: string; category: string; category_name: string; branch: string; branch_name: string
  status: string; daily_rate: string; security_deposit: string; seats: number; transmission: string; fuel_type: string; images: Img[]
}

type Kind = 'text' | 'int' | 'money' | 'date' | 'bool' | 'area'
/** [field, label, kind, required] */
const SECTIONS: [string, [string, string, Kind, boolean?][]][] = [
  ['Vehicle', [
    ['name', 'Vehicle name', 'text', true], ['manufacturer', 'Manufacturer', 'text', true], ['model', 'Model', 'text', true],
    ['year', 'Year', 'int', true], ['registration_number', 'Registration number', 'text', true], ['vin', 'VIN / chassis number', 'text'],
    ['color', 'Colour', 'text'], ['seats', 'Seats', 'int', true], ['doors', 'Doors', 'int'], ['engine_capacity_cc', 'Engine (cc)', 'int'],
    ['fuel_tank_litres', 'Fuel tank (litres)', 'int'], ['mileage_km', 'Current mileage (km)', 'int'], ['has_air_conditioning', 'Air conditioning', 'bool'],
    ['description', 'Description', 'area'],
  ]],
  ['Prices and charges', [
    ['daily_rate', 'Daily rate', 'money', true], ['weekly_rate', 'Weekly rate', 'money'], ['monthly_rate', 'Monthly rate', 'money'],
    ['security_deposit', 'Security deposit', 'money'], ['late_return_charge', 'Late return charge (per day)', 'money'],
    ['extra_mileage_charge', 'Extra mileage charge (per km)', 'money'], ['included_km_per_day', 'Included km per day (empty = unlimited)', 'int'],
  ]],
  ['Insurance, licensing and service', [
    ['insurer', 'Insurer', 'text'], ['insurance_policy_number', 'Policy number', 'text'], ['insurance_expiry', 'Insurance expires', 'date'],
    ['roadworthiness_expiry', 'Roadworthiness expires', 'date'], ['registration_expiry', 'Registration expires', 'date'],
    ['next_service_date', 'Next service date', 'date'], ['next_service_mileage', 'Next service mileage', 'int'],
  ]],
]
const OPTIONAL_NULL = new Set(['weekly_rate', 'monthly_rate', 'engine_capacity_cc', 'fuel_tank_litres', 'included_km_per_day', 'next_service_mileage', 'insurance_expiry', 'roadworthiness_expiry', 'registration_expiry', 'next_service_date'])
const OMIT_WHEN_EMPTY = new Set(['doors', 'mileage_km', 'security_deposit', 'late_return_charge', 'extra_mileage_charge'])
export const FUEL_TYPES = ['petrol', 'diesel', 'hybrid', 'electric', 'lpg']

export function VehicleForm({ vehicle, onSaved, onClose }: { vehicle: Vehicle | null; onSaved: (message: string) => void; onClose: () => void }) {
  const { user } = useAuth()
  const restricted = !['company_admin', 'accountant'].includes(user?.role ?? '')
  const [err, setErr] = useState('')
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => fetchAll<Named>('/vehicle-categories/') })
  const branches = useQuery({ queryKey: ['branches'], enabled: !restricted && !vehicle, queryFn: () => fetchAll<Named>('/branches/') })
  const defaults: Record<string, unknown> = { transmission: 'automatic', fuel_type: 'petrol', has_air_conditioning: true, category: '', branch: '' }
  if (vehicle) {
    for (const [, fields] of SECTIONS) for (const [name] of fields) defaults[name] = vehicle[name] ?? ''
    Object.assign(defaults, { category: vehicle.category, transmission: vehicle.transmission, fuel_type: vehicle.fuel_type })
  }
  const f = useForm<Record<string, unknown>>({ defaultValues: defaults, values: categories.data ? defaults : undefined, resetOptions: { keepDirtyValues: true } })
  const save = useMutation({
    mutationFn: (raw: Record<string, unknown>) => {
      const body: Record<string, unknown> = {}
      for (const [key, value] of Object.entries(raw)) {
        if (key === 'branch' && (vehicle || !value)) continue
        if (value === '' || value === undefined) {
          if (OPTIONAL_NULL.has(key)) body[key] = null
          else if (!OMIT_WHEN_EMPTY.has(key)) body[key] = ''
        } else body[key] = value
      }
      return api(vehicle ? `/vehicles/${vehicle.id}/` : '/vehicles/', { method: vehicle ? 'PATCH' : 'POST', json: body })
    },
    onSuccess: () => onSaved(vehicle ? 'Vehicle updated.' : 'Vehicle added.'),
    onError: (x) => setErr(errorText(x)),
  })
  return (
    <Modal wide title={vehicle ? `Edit ${vehicle.name}` : 'Add a vehicle'} description={vehicle ? 'Price changes apply to new bookings only. The branch is changed with a transfer.' : 'You can add photos once the vehicle is saved.'} onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => { setErr(''); save.mutate(v) })} className="space-y-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Category" required {...f.register('category')}><option value="">Select a category</option>{categories.data?.results.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
          {!restricted && !vehicle && <Select label="Branch" required {...f.register('branch')}><option value="">Select a branch</option>{branches.data?.results.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select>}
          <Select label="Transmission" {...f.register('transmission')}><option value="automatic">Automatic</option><option value="manual">Manual</option></Select>
          <Select label="Fuel type" {...f.register('fuel_type')}>{FUEL_TYPES.map((x) => <option key={x}>{x}</option>)}</Select>
        </div>
        {SECTIONS.map(([title, fields]) => (
          <fieldset key={title} className="grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
            <legend className="eyebrow">{title}</legend>
            {fields.map(([name, label, kind, required]) =>
              kind === 'bool' ? (
                <label key={name} className="check self-end pb-2"><input type="checkbox" {...f.register(name)} />{label}</label>
              ) : kind === 'area' ? (
                <TextArea key={name} className="sm:col-span-2" label={label} rows={3} {...f.register(name)} />
              ) : (
                <Field key={name} label={label} required={required} type={kind === 'int' ? 'number' : kind === 'date' ? 'date' : 'text'}
                       inputMode={kind === 'money' ? 'decimal' : undefined} pattern={kind === 'money' ? '\\d+(\\.\\d{1,2})?' : undefined}
                       title={kind === 'money' ? 'An amount such as 50.00' : undefined} placeholder={kind === 'money' ? '0.00' : undefined} {...f.register(name)} />
              ),
            )}
          </fieldset>
        ))}
        {err && <Alert tone="error">{err}</Alert>}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button disabled={save.isPending} className="btn-primary">{save.isPending ? 'Saving…' : vehicle ? 'Save changes' : 'Save vehicle'}</button>
        </div>
      </form>
    </Modal>
  )
}
