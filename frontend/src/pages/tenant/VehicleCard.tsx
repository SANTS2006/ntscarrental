import { Link } from 'react-router-dom'
import { Fuel, Gauge, Users } from 'lucide-react'
import { VehiclePhoto } from '../../ui/art'
import { money, words } from '../../ui/format'

export interface PublicVehicle {
  id: string; name: string; manufacturer: string; model: string; year: number; category: string; branch: string
  branch_city: string; description: string; color: string; seats: number; doors: number; transmission: string
  fuel_type: string; has_air_conditioning: boolean; daily_rate: string; weekly_rate: string | null
  monthly_rate: string | null; security_deposit: string; extra_mileage_charge: string; late_return_charge: string
  images: { url: string; is_primary: boolean; kind: string }[]
}

export function VehicleCard({ slug, v, search = '' }: { slug: string; v: PublicVehicle; search?: string }) {
  const photo = v.images.find((i) => i.is_primary) ?? v.images[0]
  return (
    <Link to={`/rentals/${slug}/vehicles/${v.id}${search}`} className="card tilt group flex flex-col overflow-hidden">
      <VehiclePhoto src={photo?.url} alt={v.name} className="aspect-[16/10]" />
      <div className="flex flex-1 flex-col p-5">
        <p className="eyebrow">{v.category} · {v.year}</p>
        <h3 className="mt-1.5 text-lg font-semibold text-strong">{v.name}</h3>
        <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs font-medium text-muted">
          <li className="flex items-center gap-1.5"><Users size={14} />{v.seats} seats</li>
          <li className="flex items-center gap-1.5"><Gauge size={14} />{words(v.transmission)}</li>
          <li className="flex items-center gap-1.5"><Fuel size={14} />{words(v.fuel_type)}</li>
        </ul>
        <div className="mt-5 flex items-end justify-between gap-3 border-t border-line pt-4">
          <p><span className="display tabular text-2xl text-strong">{money(v.daily_rate)}</span><span className="text-sm text-muted"> / day</span></p>
          <span className="link text-sm">View and book</span>
        </div>
      </div>
    </Link>
  )
}
