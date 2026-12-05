export interface Invoice {
  id: string; number: string; tenant: string; tenant_name: string; plan: string; plan_name: string; months: number
  amount: string; currency: string; status: 'open' | 'paid' | 'void'; due_date: string
  period_start: string | null; period_end: string | null; paid_at: string | null; method: string
  external_reference: string; notes: string; created_at: string
}

export const INVOICE_TONE = { open: 'amber', paid: 'green', void: 'grey' } as const
export const INVOICE_WORDS = { open: 'Awaiting payment', paid: 'Paid', void: 'Cancelled' } as const
