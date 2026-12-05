export interface Booking {
  id: string; reference: string; status: string; source: string; customer: string; customer_name: string
  vehicle: string; vehicle_name: string; pickup_branch_name: string; return_branch_name: string
  start_at: string; end_at: string; currency: string; total_amount: string; deposit_amount: string; amount_paid: string
  extra_charges: string; balance_due: string; deposit_due: string; hold_expires_at: string | null; notes: string; cancel_reason: string
  created_at: string; history: { from_status: string; to_status: string; note: string; created_at: string }[]
}

export interface Named { id: string; name: string }
