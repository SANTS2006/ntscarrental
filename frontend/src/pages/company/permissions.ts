// Mirrors backend/apps/accounts/rbac.py, for display only: the server decides what is allowed.
export const PERMISSION_LABELS: Record<string, string> = {
  'staff.manage': "Register and manage staff",
  'branches.manage': "Manage branches",
  'vehicles.view': "View fleet",
  'vehicles.manage': "Create and edit vehicles, change status",
  'reservations.view': "View reservations",
  'reservations.manage': "Create and change reservations",
  'customers.manage': "Register and edit customers",
  'handover.process': "Process vehicle handovers and returns",
  'payments.view': "View payments",
  'payments.record': "Record payments and issue receipts",
  'expenses.manage': "Record and edit expenses",
  'reports.view': "View reports",
  'maintenance.manage': "Manage maintenance records",
  'payroll.manage': "Manage salaries and payroll",
  'pricing.manage': "Manage extras and pricing rules",
  'services.manage': "Manage services and QR catalogues",
  'refunds.manage': "Approve and process refunds",
  'deposits.manage': "Deduct from and release security deposits, resolve disputes",
}

export const ROLE_DEFAULTS: Record<string, string[]> = {
  branch_manager: ['customers.manage', 'deposits.manage', 'expenses.manage', 'handover.process', 'maintenance.manage', 'payments.view', 'refunds.manage', 'reports.view', 'reservations.manage', 'reservations.view', 'services.manage', 'staff.manage', 'vehicles.manage', 'vehicles.view'],
  rental_agent: ['customers.manage', 'handover.process', 'reservations.manage', 'reservations.view', 'vehicles.view'],
  cashier: ['customers.manage', 'payments.record', 'reservations.manage', 'reservations.view', 'vehicles.view'],
  fleet_officer: ['maintenance.manage', 'vehicles.manage', 'vehicles.view'],
  accountant: ['expenses.manage', 'payments.view', 'reports.view'],
  mechanic: ['maintenance.manage', 'vehicles.view'],
}
