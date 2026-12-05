# Build history, phase by phase

Notes written at the time; later entries supersede earlier limits.

## Status: Phase 1 complete (foundation)

Implemented and tested:
- Environment-based settings (Neon via `DATABASE_URL`, Redis optional, secrets only from env).
- Tenant model + settings; `TenantScopedModel` base with fail-closed `for_tenant()`.
- Custom `User` with 9 roles, DB check constraints (only platform admins lack a tenant), Argon2 hashing.
- `TenantScopedMixin`: backend tenant + branch isolation (foreign IDs return 404, `tenant` never client-settable).
- JWT login (rate limited, no account enumeration), change-password, first-login enforcement, temp-password expiry.
- Branch API (`/api/v1/branches/`) as the reference isolated resource.
- Append-only audit log (code guard + PostgreSQL trigger) with secret scrubbing.
- OpenAPI docs at `/api/docs/`.
- Frontend scaffold: Vite, React, TS, Tailwind, Router, TanStack Query, RHF, Zod; API client + dev proxy.

## Phase 19 complete (security hardening and testing)

- Fixed: a forged `X-Forwarded-For` header could dodge rate limits; reused or cut-off idempotency keys could
  report an office payment as recorded when it was not; changing a password left other sessions signed in.
- Django admin and API docs off by default; security headers; request and image size limits; own rate limits
  for webhooks and sensitive changes; `manage.py check --deploy` warnings.
- Route-by-route access and isolation tests. Details and go-live list: [docs/SECURITY.md](SECURITY.md).

## Report limits addressed (after Phase 18)

- Reports cover up to five years, with quick period buttons (the dashboard still stops at 400 days).
- Fleet report shows distance driven, from handover and return odometer readings.
- Vehicle profitability shares general expenses and salaries by days booked, equally, or not at all.
- Staff can have a report emailed daily, weekly or monthly (to their own address only). Needs Celery beat, or
  run `manage.py send_scheduled_reports` hourly. Real Brevo attachment delivery is untested.
- The Neon database was migrated on 2026-12-04. It has no accounts yet.

## Phase 18 complete (backup and disaster recovery)

- Manual and scheduled database backups to Cloudflare R2, encrypted (AES-256-GCM) before upload.
- A backup is "verified" only after it is downloaded again, checksummed, decrypted and readable.
- Retention that never removes the newest verified backup; failures email the backup administrators.
- Restores go only into a separate recovery database, never over the live one, and need a verified backup,
  your password and a typed confirmation. Backup access is its own permission.
- Platform > Backups screen; commands `backup_access`, `run_backup`, `restore_backup`.
- Setup, restore steps and drills: [docs/BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md).

Limits: real R2 and `pg_dump`/`pg_restore` have **not** been exercised (tests use a local folder and SQLite),
so run a recovery drill before relying on it. Files held in Cloudinary are not part of these backups.

## Phase 17 complete (reports and exports)

- 16 reports (`/reports/<key>/`): financial summary, revenue over time / by vehicle, category, branch, collections by method, outstanding balances, refunds, deposits held, expenses by category and branch, reservations and conversion, fleet utilisation and idle vehicles, vehicle profitability, staff performance, payroll.
- CSV (formula-injection safe) and PDF export; every export is audited. `reports.view` required; branch staff are always limited to their branch; payroll figures only for those allowed.
- **Accounting fix:** refunds now record their rental portion; returning a deposit no longer reduces revenue (dashboards and profitability use the same rule). A data migration estimates it for earlier refunds.
- 389 backend tests pass; every report and the PDF download checked in the browser.
- Limits: reports are computed on demand (fine for small and mid-size fleets; periods capped at 400 days); utilisation measures booked time; salaries and overheads are not allocated to vehicles; no scheduled emailed reports.

## Phase 16 complete (notifications and real-time)

- In-app notifications with categories, read/unread and per-person preferences (in-app on, email off by default for staff). Audience is computed on the server: same company, matching permission, own branch for branch staff, never the person who did the action.
- Staff events come from the audit trail; customers get an in-app notice and email when a booking is confirmed, cancelled, collected, returned, completed or refunded, plus collection, return and daily late-return reminders.
- Live updates over `/ws/notifications/` (Django Channels). The socket authenticates by first message (no token in the URL), checks the Origin, and stops for expired tokens, disabled users or suspended companies.
- **Production:** serve with ASGI, e.g. `daphne config.asgi:application`; the reverse proxy must forward WebSocket upgrades for `/ws/`; set `REDIS_URL` (without it, live updates work in a single process only) and run Celery worker + beat for reminders.
- 376 backend tests pass; live delivery, bell and preferences checked in the browser (in-memory channel layer; Redis not tested).

## Phase 15 complete (services, event requests, QR catalogue)

- **Services** (`/services/`, permission `services.manage`): price or "on request", terms, photo; shown on the company website.
- **Enquiries:** website form and QR catalogue create a request only; they never reserve a vehicle or take payment. Rate limited (10/hour per visitor). Staff review, quote (emailed), approve or reject, then convert into a normal reservation with the usual availability, licence and price checks.
- **QR catalogues** (`/catalogue-links/`): random 128-bit link per company or branch, printable PNG, visit count, can be switched off. Mobile page at `/c/<token>`.
- Branch staff see their branch's requests and unassigned ones. 363 backend tests pass; QR enquiry, services and quoting checked in the browser.
- Limits: staff request list refreshes every 15 s (live push is Phase 16); converted reservations use standard rates, not the quoted amount; the customer needs an account with licence details before conversion; the QR link uses `FRONTEND_BASE_URL`, so set it to your real domain before printing.

## Phase 14 complete (salary and payroll)

- Salary structures (monthly, weekly, daily, commission) with fixed or percent components, effective dates and full history.
- Payroll runs: draft, one-off adjustments, approve, record payment, payslip PDF. Nobody can be paid twice for overlapping periods; paid payslips cannot change.
- Access: company admin, or a person granted `payroll.manage` (branch-restricted ones see only their branch, cannot set their own salary, and cannot approve a run that includes them). Employees see only their own approved pay (`My salary`). Payslip emails contain no amounts.
- Dashboards add paid salaries to expenses for those allowed to see payroll; others see no payroll figure.
- Not done: statutory tax tables (taxes are components you configure; have an accountant confirm them), pro-rating for joiners and leavers, bank or mobile-money payout integration (payments are recorded, not sent).

## Screen gaps closed after the end-to-end run

- Vehicle add and edit with every price, charge, insurance and service field; Refunds screen (approve, reject, mark paid) and a Refund button on payments; Pricing screen (extras and rules).
- Dashboard revenue includes charges and damage recovered from deposits; platform dashboard shows vehicles and bookings; the platform name has one source (`PLATFORM_NAME` only seeds it).
- Sessions survive reloads and renew after 15 minutes: the refresh token is an httpOnly, SameSite=Strict cookie. **Deployment: serve the frontend and `/api` from the same site over HTTPS.**
- Verified in the browser: reload, sign-out, vehicle edit, pricing, payroll through payment, platform figures. 348 backend tests pass.

## End-to-end run (after Phase 13)

One full rental was driven through the running app (throwaway SQLite, captured email, no live services): company registration, forced password change, branch, staff, vehicles, customer sign-up and verification, licence, booking, cash payment in a shift, receipt, signing, handover, return, deposit deductions, release and inspection. Money reconciled; agreement, handover and return PDFs generated.

Fixed: users were stuck on "Choose a new password" after changing it (every new admin and staff member); receipt links opened a new, signed-out tab; the company menu scrolled sideways; errors showed as raw JSON; "Sign in" showed to signed-in customers; outdated booking note.

Still open: no vehicle edit screen (deposit, mileage and late charges cannot be changed after adding); the add-vehicle form omits weekly/monthly rates and mileage/late charges; no refunds approval screen; no extras/pricing-rule screens; dashboard revenue excludes charges and damage recovered from deposits (vehicle profitability includes them); platform dashboard lacks vehicle/booking figures; emails use `PLATFORM_NAME` while the website uses the name saved in platform settings; a page reload signs you out. Not covered: Monime, Cloudinary uploads, Google sign-in, real email, Redis/Celery, PostgreSQL.

## Phase 13 complete (cashier shifts and dashboards)

- **Cash shifts** (`/shifts/`): one open shift per cashier; with `REQUIRE_CASHIER_SHIFT=true` cashiers cannot take cash without one. Expected cash = opening + cash payments + additions − removals − cash refunds. Closing records the count and variance (explanation required if it differs). Drawer changes need another person with `refunds.manage`. Closed shifts cannot change. Only the cashier closes their own drawer.
- **Dashboards** (`/dashboard/`): cashiers see only their own figures; managers only their branch; company admins everything with date, branch, vehicle, status, method and employee filters; accountants (or `?view=finance`) see collections, refunds, deposits held, expenses and net.
- UI at `/company/dashboard` with stat cards, bar charts, date filters and shift open/close. 327 backend tests pass; frontend builds; not browser-tested.

Limits: the UI exposes only date and view filters (branch/vehicle/employee filters are API only); no drawer-adjustment screen or printable shift report yet; no exports (Phase 17); utilisation counts booked or rented time, not odometer use; managers cannot force-close an abandoned shift.

## Phase 12 complete (maintenance, expenses, fleet documents)

- Maintenance jobs (`/maintenance/`, configurable `/maintenance-types/`): scheduling blocks the vehicle and refuses to overlap a booking; start, complete (updates mileage and next service, repairs linked damage, records one expense) and cancel. Mechanics see only jobs assigned to them or unassigned.
- Expenses (`/expenses/`): never deleted or edited; mistakes are voided with a reason.
- Fleet documents: private upload with expiry date, 120 s signed links, views audited.
- Reminders (`/maintenance/reminders/`) for insurance, roadworthiness, registration, document and service due (date or within 500 km), plus a daily Celery email to admins and branch managers.
- Per-vehicle profitability (`/maintenance/profitability/`): rental money less rental refunds, plus deposit deductions, less expenses. Deposits are not income. Cost basis only: no payroll or overhead allocation.
- Staff "Maintenance" page. 317 backend tests pass; frontend builds; not browser-tested.

Not done: document upload and maintenance-type management screens (APIs exist); documents are images only (no PDF); general (non-vehicle) expenses are not in vehicle profitability.

## Phase 11 complete (inspections, damage, security deposits)

- **Photos:** private condition photos per rental and stage (`/inspections/{reservation}/photos/`), viewed via 120 s signed links; handover photos close shortly after handover.
- **Damage:** records for existing (handover) and new (return) damage, severity/cost/repair status; before-and-after comparison endpoint.
- **Deposit ledger:** immutable entries (collected, deduction, refund, reversal), kept apart from rental income. Deductions need the vehicle returned, a reason, the staff member, and evidence (photo or new-damage record, or settlement of outstanding return charges). Pre-existing damage cannot be charged. Remaining deposit is released through the refund approve/process workflow. Customers can dispute; upholding reverses the deduction. New permission `deposits.manage`.
- Fixed: processing an overpayment or late-payment refund no longer reduces the customer's deposit or rental balance.
- 306 backend tests pass; frontend builds; new screens and real Cloudinary private photos are not tested live.

Not done: deposit statement PDF; refunds screen for approving/processing (API only); damage-repair costs are not yet linked to maintenance expenses (Phase 12).

## Phase 10 complete (agreements, handover, return)

- **Agreements:** issued automatically when a booking is confirmed; content frozen with a SHA-256 hash; records cannot be edited or deleted; customer e-signature (typed name + explicit acceptance, IP and time recorded) and optional company countersignature; PDF download. `/rental-agreements/`.
- **Handover** (`/handovers/{reservation}/`, permission `handover.process`): requires full rental and deposit payment, a signed agreement, identity and licence checks, no earlier than 24 h before pickup, vehicle in service and not still out; records mileage, fuel, existing damage, accessories and customer acknowledgement; rental becomes active.
- **Return** (`/returns/{reservation}/`): server-calculated late fee (per started day after the grace period), excess mileage (`included_km_per_day`, frozen at booking), missing fuel (`fuel_price_per_litre`) and staff-entered charges; charges are added to the balance and can be paid. One-way returns move the vehicle to the return branch. Overdue rentals block bookings in the next 24 h.
- **Inspection** (`/inspections/{reservation}/`): pass makes the vehicle available, fail marks it damaged. Handover and return PDF reports. Staff "Rentals" board and customer agreement signing in the UI.
- 293 backend tests pass; frontend builds; new screens not browser-tested.

Not done: inspection photos, damage records with before/after comparison, security-deposit deductions and refunds ledger (Phase 11); fuel price, grace period and `included_km_per_day` have no settings screen yet; one-way returns do not re-check future bookings at the original branch; electronic signatures are a recorded acceptance, not a certified digital signature (get legal review); agreement terms come from the company's published policies.

## Phase 9 built (payments, receipts, refunds): NOT yet tested against Monime

- **Online (Monime):** `POST /payments/initiate/`. The server computes the amount, creates a checkout session and extends the vehicle hold while the customer pays. Returning to the success URL never credits anything.
- **Webhook** `/payments/webhooks/monime/`: HMAC-SHA256 signature (`t_rawbody`, base64), 300 s replay window, each event id processed once, and the session is re-fetched from Monime before crediting. A 5-minute Celery job reconciles lost webhooks.
- **Office payments:** `POST /payments/record/` (cash, office mobile money, other) with `Idempotency-Key`; cashiers see only their own records.
- **Receipts:** immutable snapshot, per-company sequential numbers, emailed, printable page.
- **Refunds:** request, approve, process; no self-approval except company admin. Cancellations and late or excess payments queue refund requests.
- Bookings confirm once `booking_payment_percent` (default 100%) of rental + deposit is paid.

Before going live:
1. Set the `MONIME_*` variables. `MONIME_AMOUNT_UNIT` is not stated in Monime's docs; until you set it, online payments are refused.
2. Run a real sandbox payment. The line-item shape (docs examples disagree) and webhook payload are unverified; tests use a fake gateway.
3. Verification checks the session id, reference and status, **not the amount** returned by Monime.
4. Monime documents no refund API: "process" records a payout you made yourself.
5. All companies share one Monime space, so money settles to the platform account; paying companies out is not built.
6. Cashier shifts, deposit ledger/deductions and refund-policy rules come in later phases. There is no staff refunds screen yet.

## Phase 2 complete (authentication)

- Customer registration per company (`X-Tenant-Slug` header), explicit terms acceptance stored as `ConsentRecord`.
- Six-character email codes: HMAC-hashed at rest, expiring, single-use, attempt-limited, resend cooldown.
- Unverified customers are blocked from protected APIs (`CustomerEmailVerified`).
- Google sign-in/registration (server-side ID-token verification; customers only; terms acceptance required).
- Password reset (revokes all sessions), change password, email change with re-verification, profile update,
  logout, logout-all, session list, account deactivation, new-IP login alerts, per-email login lockout.
- Brevo email via Celery with retry and duplicate protection; tenant-branded templates.
- Frontend: login, register, verify-email pages (React Hook Form + Zod).

Known limits / decisions needed:
- Emails are globally unique, so one address cannot be a customer of two companies. Per-tenant customer identity
  needs a design decision before Phase 7.
- Brevo and Google were tested against stubs only; real delivery/verification needs your credentials.
- Tokens live in memory (reload = sign out) until httpOnly-cookie refresh is added.
- Frontend has no tests yet; backend has 44.

## Phase 3 complete (platform admin and tenant onboarding)

- `/api/v1/platform/` (platform admin only): dashboard, companies (register, edit, suspend, reactivate), plans, settings (WhatsApp).
- `/api/v1/public/platform/` and `/api/v1/public/tenants/<slug>/`: public branding data (suspended companies hidden).
- Registration creates tenant + settings + company admin atomically, then sends a branded Brevo email with the login URL, email and temporary password.
- Temporary password: initials of the company name + `@` + year (`Newton Car Rentals` -> `NCR@2026`; rules in `apps/tenants/services.py`). Stored hashed, never logged or audited, expires after `TEMP_PASSWORD_TTL_HOURS`, forces a change before any API access.
- Suspension is immediate (tokens are rejected on the next request). A company's credentials cannot sign in on another company's login (`X-Tenant-Slug`).
- Frontend: platform dashboard, companies list/registration form, settings, forced change-password page.

Known limits:
- The temporary-password onboarding follows the spec. The preferred invitation-link flow is not built yet; the password is emailed in plain text, so keep the short expiry.
- Company logo upload waits for the Cloudflare R2 phase (colours and branding fields work now).
- Dashboard shows only real data (companies, customers, failed logins). Vehicle/reservation/revenue/subscription-revenue tiles come with those modules.
- Plans can be defined, but limits are not enforced and subscriptions are not billed yet.
- Frontend tests do not exist yet; backend has 70 tests.

## Phase 4 complete (public websites and branding)

- Central platform website at `/`: Home, Features, How it works, Pricing (live plans from the API), FAQ, About, Contact, legal pages, floating WhatsApp button (number set in platform settings).
- No login button in the navbar. Five consecutive clicks in the empty navbar zone (`data-secret-login-zone`, logic in `useSecretClicks`) open `/login`; any outside click or a 2.5 s pause resets the count. `/login` also works directly. Verified in a browser.
- Company websites at `/rentals/:slug` themed with the company's colours: Home, Vehicles, About, FAQ, Contact, six policy pages, sign in / register.
- `GET/PATCH /api/v1/company/site/` lets a company admin edit branding, homepage text, FAQs, policies, SEO fields and WhatsApp. No id in the URL, so it can only ever touch the caller's own company; invalid input saves nothing.
- SEO: per-page title/description/canonical/Open Graph, `robots.txt` (private areas disallowed), `/sitemap.xml` (live companies only).
- All company-authored content is stored as plain text and rendered escaped (no raw HTML).

Known limits:
- Platform legal pages are placeholders flagged for legal review; they are not yet editable from the admin dashboard.
- Vehicle listing/search is an honest empty state until Phases 6-7. Services, offers and event-request pages arrive with those modules.
- No logo upload yet (R2 phase). No 3D hero or dashboard preview images yet (planned for the polish phase).
- Client-rendered React: `<head>` tags are set after load. True prerendering/SSR for crawlers is still to do before launch.
- The sitemap URL host comes from `FRONTEND_BASE_URL`; `robots.txt` references `/sitemap.xml` relatively and must be served at the site origin.
- Company-admin site settings page exists at `/company/site`, but there is no company dashboard shell yet.
- Backend: 88 tests. Frontend: still none.

## Phase 5 complete (branches and staff)

- `/api/v1/staff/`: list, create, edit, deactivate, reactivate, reset temporary password. Company admins manage all staff; branch managers only staff of their own branch and only the roles rental agent, cashier, fleet officer, mechanic (their requests to place staff elsewhere are pinned to their own branch). Other branches' / companies' staff return 404.
- Staff onboarding: random 12-character temporary password (not the predictable company-initials scheme), hashed, expires after `TEMP_PASSWORD_TTL_HOURS`, forced change at first sign-in, branded email with login URL.
- `StaffProfile`: employment ID (unique per company), date, status. "Terminated" immediately deactivates the account and revokes sessions. Admins cannot edit/deactivate themselves.
- Branch manager assignment (`POST /branches/{id}/assign-manager/`), branch staff counts, branch transfers via staff edit (audited with before/after).
- Central permission registry (`apps/accounts/rbac.py`): role defaults plus per-person extra permissions granted by the company admin. Later modules should call `has_perm(user, "<code>")`.
- Frontend: company dashboard shell with Branches, Staff and Website pages.
- Tests now run with `config.settings_test` (in-memory SQLite, no Redis/Brevo/Google), so they can never touch your real `.env` services. 125 backend tests.

Known limits:
- Branch performance and branch financial views need reservations/payments data (later phases). Vehicle allocation and transfers arrive with the fleet module.
- Staff profile pictures and the frontend pages are not covered by automated or browser tests yet (the frontend type-checks and builds).
- Staff email changes are not available (they need their own verified flow).
- Each person has exactly one role; there is no multi-role assignment.

## Phase 8 complete (pricing, quotes, reservations)

- Pricing engine (`apps/reservations/pricing.py`): server-side only, Decimal money. Billable days = ceil(hours/24); cheapest of daily / weekly / monthly packages from the vehicle's own rates; percentage rules (seasonal, holiday, promo, weekend, long-term discount; capped so rules never remove more than 90%); extras (per day or per rental, quantity limits); company tax rate. The security deposit is reported separately and is never counted as revenue. The client never sends a price.
- Quotes: `POST /public/tenants/<slug>/quote/` (no login) and `POST /quotations/` (staff). Extras and pricing rules: `/extras/`, `/pricing-rules/` (new `pricing.manage` permission; company admin by default), public `/public/tenants/<slug>/extras/` and `/branches/`.
- Reservations (`/reservations/`): create (customer, or staff for a walk-in customer), list/detail, cancel. A booking places a timed hold on the vehicle in one transaction (row lock + overlap check; PostgreSQL exclusion constraint as the final guard), snapshots the full price breakdown and driver details, requires explicit terms acceptance, enforces licence validity through the rental end and the company's minimum driver age, limits open unpaid holds per customer (default 3), supports `Idempotency-Key`, and returns 409 `price_changed` with the new quote if `expected_total` no longer matches.
- Lifecycle: all 14 statuses with a validated transition map and an append-only status history. Unpaid holds expire automatically (`expire_unpaid_reservations`, Celery beat every 60 s; lapsed holds also never block searches). `confirm_reservation` converts a hold into a firm reservation; it is meant to be called ONLY by the payment layer in Phase 9, so a reservation cannot be confirmed without verified payment yet.
- Branch isolation: branch-restricted staff only see reservations picked up at their branch and can only book vehicles at their branch.
- Frontend: booking panel on the vehicle page (dates, return location, extras, server quote, terms, reserve) and "My reservations" with cancel in the customer account.
- Backend suite passes (new reservation tests included). Frontend builds; the booking UI is not browser-tested.

Not done / notes:
- No payment yet: reservations stay "awaiting payment" until Phase 9; the vehicle is released automatically when the hold expires.
- Hourly rates, delivery-distance fees, one-way return fees, holiday calendars and rental agreements/PDFs are not built (extras can model delivery fees). Quotes are calculated on demand and recorded as a snapshot at booking time rather than stored as separate quotation records.
- Staff screens for reservations, extras and pricing rules are not built yet (APIs exist).
- Cancellation refund rules arrive with refunds in Phase 9.
- The Celery beat job needs a worker plus beat process and Redis in production.

## Phase 7 complete (customer accounts)

- Customer driver profile (`/api/v1/customers/me/`): DOB (16+ here; the rental minimum age is enforced at booking), licence number (unique per company), expiry, country, class, emergency contact.
- Private documents (`/customers/me/documents/`): licence front/back, ID, passport, proof of address. Stored as private ("authenticated") Cloudinary assets; the storage id is never returned. Downloads use API-signed URLs that expire after 120 s. Customers can delete only unverified documents.
- Staff (`customers.manage`: cashier, agent, branch manager, admin) can list/search the company's customers, register walk-ins (the customer activates the account with an emailed code), view documents (every view is audited) and verify/reject them (rejection needs a reason).
- Saved vehicles (`/customers/me/saved-vehicles/`).
- Frontend: customer account page (`/rentals/:slug/account`: driver details, documents, saved vehicles) and a staff Customers page. 
- 210 backend tests (all stubbed storage). Frontend builds; new pages are not browser-tested. The JS bundle is ~500 kB; code-splitting is planned for the performance phase.

Known limits / open decisions:
- **Email is still globally unique**: one address cannot be a customer of two companies. Per-company customer identity touches every account lookup; decide before launch.
- Customer reviews, support requests, a "saved vehicle" button on vehicle pages, and data-retention/deletion workflows are not built yet.
- Real Cloudinary private upload + signed download has not been smoke-tested with your credentials.

## Phase 6 complete (fleet, availability, vehicle images)

Storage decision: **Cloudinary** for images and documents (`apps/core/storage.py`, server-side upload only, secret never reaches the browser); **Cloudflare R2 is reserved for backups and recovery** (Phase 18).

- Vehicle images: `POST /vehicles/{id}/images/` (multipart), `DELETE .../images/{id}/`, `POST .../images/{id}/primary/`. Files are decoded with Pillow (JPEG/PNG/WebP only, 5 MB default, 12 per vehicle), stored under `rental/<tenant_id>/vehicles/<vehicle_id>/`. SVG/HTML disguised as images are rejected. If Cloudinary is unconfigured or down the API says so; nothing is faked.
- Vehicles can never be deleted through the API (set status to `inactive`).
- Frontend: staff Vehicles page (add vehicle, change status, upload photo; actions follow the user's permissions), public vehicle search (dates, category, transmission, fuel, seats, price) and vehicle detail pages. Online booking is still disabled on the detail page until Phases 8-9.
- 189 backend tests pass (tests never use your real Cloudinary/Neon/Brevo; they run on `config.settings_test`). The frontend builds but the new pages are not browser-tested.

Earlier notes for this phase:

- `/api/v1/vehicles/`, `/vehicle-categories/`, `/availability/`, `/vehicles/{id}/blocks/`, `/set-status/`, `/transfer/`; public `/public/tenants/<slug>/vehicles/`, `/categories/`.
- Default categories seeded per company; custom categories allowed. Branch-scoped fleet access, permission-gated writes (`vehicles.view` / `vehicles.manage`), transfer history, audited status changes.
- Availability engine: half-open periods, company-timezone parsing stored as UTC, lapsed holds ignored, unbookable statuses excluded, service-layer row lock + overlap check.
- PostgreSQL exclusion constraint (migration `fleet/0002`) makes overlapping active blocks impossible at the database level. It and the 8-thread concurrency test are UNVERIFIED: they only run when `TEST_DATABASE_URL` points at a throwaway PostgreSQL (2 tests currently skipped). Do not point it at production.
- `/auth/me/` now returns the user's `permissions` for UI gating.
- 174 backend tests pass.

Not done in Phase 6: pricing rules beyond base rates (Phase 8), document-expiry reminders (Phase 12), a vehicle edit form and transfer/blocks UI (the APIs exist), real-Cloudinary upload verification (needs a manual smoke test with your credentials).

Not yet built: Phase 7 onward.

