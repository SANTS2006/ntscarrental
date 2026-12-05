# Architecture

```
Browser (React) --HTTPS--> Reverse proxy --> Daphne (Django REST + Channels) --> PostgreSQL (Neon)
                                |                     |--> Redis (cache, limits, queue, live updates)
                           static build               |--> Celery worker and beat
                                                      |--> Brevo, Cloudinary, Monime, Google, Cloudflare R2
```

## Tenancy
One database and schema. Every company-owned table has `tenant_id` and inherits `TenantScopedModel`;
`objects.for_tenant(None)` returns nothing. The company of a signed-in user comes from their record, never from
the request. `X-Tenant-Slug` only says which public website is being used. Branch roles are also limited to
their branch.

## Backend apps (`backend/apps`)
| App | Responsibility |
|---|---|
| core | base models, permissions, errors, email, file storage, health, security middleware |
| accounts | users, sign-in, codes, sessions, role permissions |
| tenants | companies, settings, public websites, plans, platform dashboard |
| branches, staff | locations and employees |
| fleet | vehicles, categories, images, availability blocks, transfers |
| customers | driver profiles, private documents, saved vehicles |
| reservations | quotes, pricing rules, extras, booking lifecycle, holds |
| payments | payments, receipts, refunds, Monime adapter, cashier shifts |
| rentals | agreements, handover, return, inspection, damage, deposits |
| maintenance | jobs, expenses, fleet documents, reminders, profitability |
| reports | dashboards, report library, exports, scheduled emails |
| payroll | salary structures, runs, payslips |
| offerings | services, enquiries, QR catalogue |
| notifications | in-app notices, live socket, reminders |
| backups | encrypted backup, verification, restore |
| audit | append-only record of actions and the log screen |
| billing | subscription invoices, checkouts, plan limits |
| feedback | reviews and support tickets |
| monitoring | recorded errors and request statistics |

Business rules live in each app's `services.py`; views check permission and shape requests.

## Main relationships
```
Tenant 1-* Branch 1-* Vehicle 1-* VehicleBlock (hold, rental, maintenance; may not overlap)
Tenant 1-* User (staff, customer)      Customer 1-1 profile, 1-* documents
Reservation: customer, vehicle, pickup and return branch
  1-* Payment 1-1 Receipt, 1-* Refund
  1-1 RentalAgreement, VehicleHandover, VehicleReturn, ReturnInspection
  1-* DepositEntry (separate ledger), DamageRecord
Vehicle 1-* MaintenanceRecord 1-0..1 Expense
PayrollRun 1-* PayrollItem (a paid item is the payslip)
```

## Rules that keep records consistent
- Double booking: row lock and overlap check, plus a PostgreSQL exclusion constraint.
- Money is credited in one place (`payments.services.mark_succeeded`), idempotently.
- Online payment success comes only from a verified webhook or a re-check with the gateway.
- Signed agreements, handovers, returns, paid payslips and audit entries are not edited.
- Deposits are never counted as revenue.

## Performance
- List screens run a fixed number of queries however many rows there are (`test_performance.py`).
- Lists are paged, 25 per page. Indexes cover the company and date filters used by dashboards and reports.
- The frontend downloads each screen when first opened.
- Reports are calculated on request; `vehicle profitability`, `deposits held` and similar read all matching rows
  into memory. Not load-tested: measure before expecting very large companies.
- Public pages written by the server are cached for 60 seconds, anonymous public data for 30.
