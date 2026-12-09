// Phone number in two steps: choose the country code first, then type the number. The value kept in the form is
// the full international number, such as +23276123456, so the server and everything that reads it see one format.
import { useId, useState } from 'react'
import { useController, type Control, type FieldValues, type Path } from 'react-hook-form'
import { ChevronDown } from 'lucide-react'
import { Frame } from './kit'

// [ISO code, country, dial code]. West Africa first, then the rest alphabetically.
export const COUNTRIES: [string, string, string][] = [
  ['SL', 'Sierra Leone', '232'], ['LR', 'Liberia', '231'], ['GN', 'Guinea', '224'], ['GH', 'Ghana', '233'], ['NG', 'Nigeria', '234'],
  ['GM', 'Gambia', '220'], ['SN', 'Senegal', '221'], ['CI', "Côte d'Ivoire", '225'], ['ML', 'Mali', '223'], ['BF', 'Burkina Faso', '226'],
  ['TG', 'Togo', '228'], ['BJ', 'Benin', '229'], ['NE', 'Niger', '227'], ['MR', 'Mauritania', '222'], ['CV', 'Cape Verde', '238'], ['GW', 'Guinea-Bissau', '245'],
  ['DZ', 'Algeria', '213'], ['AO', 'Angola', '244'], ['AU', 'Australia', '61'], ['AT', 'Austria', '43'], ['BE', 'Belgium', '32'], ['BR', 'Brazil', '55'],
  ['CM', 'Cameroon', '237'], ['CA', 'Canada', '1'], ['CN', 'China', '86'], ['CD', 'DR Congo', '243'], ['DK', 'Denmark', '45'], ['EG', 'Egypt', '20'],
  ['ET', 'Ethiopia', '251'], ['FI', 'Finland', '358'], ['FR', 'France', '33'], ['DE', 'Germany', '49'], ['GR', 'Greece', '30'], ['IN', 'India', '91'],
  ['IE', 'Ireland', '353'], ['IL', 'Israel', '972'], ['IT', 'Italy', '39'], ['JP', 'Japan', '81'], ['KE', 'Kenya', '254'], ['LB', 'Lebanon', '961'],
  ['MA', 'Morocco', '212'], ['MX', 'Mexico', '52'], ['NL', 'Netherlands', '31'], ['NZ', 'New Zealand', '64'], ['NO', 'Norway', '47'], ['PK', 'Pakistan', '92'],
  ['PL', 'Poland', '48'], ['PT', 'Portugal', '351'], ['QA', 'Qatar', '974'], ['RW', 'Rwanda', '250'], ['SA', 'Saudi Arabia', '966'], ['ZA', 'South Africa', '27'],
  ['KR', 'South Korea', '82'], ['ES', 'Spain', '34'], ['SE', 'Sweden', '46'], ['CH', 'Switzerland', '41'], ['TZ', 'Tanzania', '255'], ['TR', 'Turkey', '90'],
  ['UG', 'Uganda', '256'], ['AE', 'United Arab Emirates', '971'], ['GB', 'United Kingdom', '44'], ['US', 'United States', '1'], ['ZM', 'Zambia', '260'], ['ZW', 'Zimbabwe', '263'],
]
const DEFAULT = 'SL'
const BY_LENGTH = [...COUNTRIES].sort((a, b) => b[2].length - a[2].length)

/** Splits a stored number into its country and the digits after the code. A number without a code is read as local. */
export function splitPhone(value: string | null | undefined, fallback = DEFAULT): { iso: string; national: string } {
  const v = (value ?? '').trim()
  if (!v.startsWith('+')) return { iso: fallback, national: v.replace(/\D/g, '').replace(/^0+/, '') }
  const digits = v.replace(/\D/g, '')
  const hit = BY_LENGTH.find(([, , dial]) => digits.startsWith(dial))
  return hit ? { iso: hit[0], national: digits.slice(hit[2].length) } : { iso: fallback, national: digits }
}

const join = (iso: string, national: string) => {
  const n = national.replace(/\D/g, '').replace(/^0+/, '')
  return n ? `+${COUNTRIES.find((c) => c[0] === iso)?.[2] ?? ''}${n}` : ''
}

interface Props {
  label: string
  value: string
  onChange: (full: string) => void
  onBlur?: () => void
  error?: string
  hint?: string
  required?: boolean
  className?: string
}

export function PhoneField({ label, value, onChange, onBlur, error, hint, required, className }: Props) {
  const id = useId()
  const [chosen, setChosen] = useState<string | null>(null)
  const parsed = splitPhone(value)
  // A country the person picked wins while it still matches the number (several countries share +1 or +44).
  const chosenDial = COUNTRIES.find((c) => c[0] === chosen)?.[2]
  const iso = chosen && (!value || (chosenDial && value.replace(/\D/g, '').startsWith(chosenDial))) ? chosen : value ? parsed.iso : DEFAULT
  const national = chosen && iso === chosen && value ? value.replace(/\D/g, '').slice(chosenDial?.length ?? 0) : parsed.national
  const dial = COUNTRIES.find((c) => c[0] === iso)?.[2] ?? ''
  const pick = (next: string) => { setChosen(next); onChange(join(next, national)) }
  return (
    <Frame label={label} error={error} hint={hint} className={className} id={id} required={required}>
      <div className="phone-field" data-invalid={!!error}>
        <label className="phone-code">
          <span className="sr-only">Country code</span>
          <span aria-hidden className="phone-code-text"><b>{iso}</b> +{dial}<ChevronDown size={14} /></span>
          <select value={iso} onChange={(e) => pick(e.target.value)} onBlur={onBlur}>
            {COUNTRIES.map(([code, name, d]) => <option key={code} value={code}>{name} (+{d})</option>)}
          </select>
        </label>
        <input id={id} type="tel" inputMode="tel" autoComplete="tel-national" value={national} maxLength={14} aria-invalid={!!error}
               aria-describedby={error ? `${id}-error` : undefined} placeholder="Phone number" onBlur={onBlur}
               onChange={(e) => onChange(join(iso, e.target.value))} />
      </div>
    </Frame>
  )
}

/** The same field wired to a react-hook-form form: `<PhoneController control={f.control} name="phone" label="Phone" />`. */
export function PhoneController<T extends FieldValues>({ control, name, ...rest }: { control: Control<T>; name: Path<T> } & Omit<Props, 'value' | 'onChange' | 'onBlur' | 'error'>) {
  const { field, fieldState } = useController({ control, name })
  return <PhoneField {...rest} value={(field.value as string | undefined) ?? ''} onChange={field.onChange} onBlur={field.onBlur} error={fieldState.error?.message} />
}
