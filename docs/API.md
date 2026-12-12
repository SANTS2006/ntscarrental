# API integration guide

Base path `/api/v1/`. JSON in and out; uploads use `multipart/form-data`. For request and response fields run
the backend with `ENABLE_API_DOCS=True` and open `/api/docs/`.

## Sign-in and sessions
1. `POST auth/login/` with header `X-Session-Cookie: 1` returns `access` and `user`, and sets the refresh
   token as an httpOnly cookie. (API clients omit the header and receive `refresh` in the body.)
2. Send `Authorization: Bearer <access>`. It lasts 15 minutes; keep it in memory only.
3. `POST auth/session/refresh/` with header `X-Requested-With: rental-app` returns a new access token
   (204 when not signed in). Each refresh token works once, so share one in-flight call.
4. `POST auth/session/logout/` with the same header.

If `user.must_change_password`, only `auth/me/`, `auth/change-password/` and logout work.

## Company websites
Send `X-Tenant-Slug: <slug>` on login, registration and Google sign-in. Public data is under
`public/tenants/<slug>/`. Anonymous `public/platform`, `plans`, `tenants/<slug>` and its `categories`, `branches`
and `reviews` may be cached for 30 seconds; everything else is `no-store`.

## Other sign-in answers
- 409 `choose_company`: the email has accounts at several companies; `details` lists `{slug, name}`. Send the login
  again with `X-Tenant-Slug`.
- 401 `two_factor_required`: the password was right; send the login again with `otp` (6 digits or a backup code).
- Two-factor (not for customers): `GET auth/two-factor/`, then `setup/` `{password}`, `enable/` `{code}`,
  `disable/` and `backup-codes/` `{password, code}`. A company administrator can
  `POST staff/{id}/reset-two-factor/`; on the server, `manage.py reset_two_factor <email>`.

## Switching roles
`user.roles` lists `{role, branch_name, active}`; `user.role` and `user.permissions` describe the role in use.
`POST auth/switch-role/` `{role}` returns the updated user (403 `role_not_held` otherwise). A company administrator
sets a person's roles with `PUT staff/{id}/roles/` `{roles: [{role, branch, extra_permissions}]}`; staff records show
the unused ones as `other_roles`. A wrong or already used code at sign-in answers 401 `two_factor_required` with a
message saying so.

## Maintenance mode
While on, the API answers 503 `maintenance` to everyone but the platform administrator. Health checks, public
platform details, payment webhooks and sign-in and password routes keep working.

## Company settings, billing, feedback and records
- `GET/PATCH company/settings/` and `POST/DELETE company/logo/` (company administrator).
- `GET company/subscription/`, `POST company/subscription/checkout/` `{plan: <code>}`. The server sets the price;
  503 `gateway_unavailable` when Monime is not configured.
- `GET/POST platform/invoices/`, `POST platform/invoices/{id}/record-payment/` `{method, reference}`
  (`bank_transfer`, `cash`, `mobile_money`, `other`) and `.../void/`.
- `reviews/` (+ `{id}/reply|hide|publish`), `support-tickets/` (+ `{id}/reply|close`),
  `public/tenants/<slug>/reviews/`.
- `GET audit-logs/?search=&from=&to=&tenant=`: platform administrator all, company administrator their own.
- `GET platform/monitoring/`, `POST platform/monitoring/errors/{id}/resolve/`.
- `GET staff/roles/` returns the permission names and each role's defaults.
- `payments/?search=` and `platform/tenants/?search=` search on the server.

Browsers may only change data from the site's own address (or one listed in `CORS_ALLOWED_ORIGINS`); anything
else gets 403 `cross_origin`.

## Conventions
- Errors: `{"error": {"code", "message", "details"}}`. For field errors read `details`.
- Lists: `{"count", "next", "previous", "results"}`, 25 per page, `?page=2`. See `frontend/src/lib/paging.tsx`.
- Money is a string with two decimals. Times are ISO 8601; the company's time zone decides calendar days.
- `Idempotency-Key` (max 64 characters) on `reservations/`, `payments/record/`, `refunds/`, `withdrawals/`: use one new key per
  intended action and reuse it only to retry that same action.
- 429 means rate limited. 403 or 404 for records you may not see.

## Profile picture
`POST auth/me/avatar/` (multipart, field `file`: JPEG, PNG or WebP) stores a 512×512 copy without photo
metadata; `DELETE` removes it. Both return the user, whose `avatar_url` is empty when there is no picture.
Needs the Cloudinary settings. The picture's address is unguessable but not access controlled.

## Website contact forms
Send `{name, email, phone, subject, message}` to `POST public/contact/` (main website) or
`POST public/tenants/<slug>/contact/` (company website); 10 per hour per address. Leave the hidden
`company_website` field empty: a filled one is accepted and thrown away. `GET contact-messages/`
(`?unread=true`) and `POST contact-messages/{id}/read|unread/` give the platform administrator the main
website's messages only, and a company administrator their own company's only.

## Live notifications
Open `wss://<host>/ws/notifications/`, send `{"type":"auth","token":"<access>"}`, receive `{"type":"ready"}`,
then `{"type":"notification","data":...}`. Reconnect with a fresh token when closed with code 4001.

## Frontend client
`frontend/src/lib/api.ts` handles the header, renewal, errors and downloads. Use `api()`, `downloadFile()`,
`errorText()`, and `usePagedList` / `fetchAll` for lists. Shared interface pieces are in `frontend/src/ui/`
(layout, form fields, dialogs and toasts, tables, charts); colours and component classes are in
`frontend/src/index.css`.

## Endpoints
| Area | Paths (under `/api/v1/`) |
|---|---|
| Health | `health/`, `health/ready/` |
| Account | `auth/login, switch-role, two-factor/*, google, register, verify-email, resend-code, password-reset/*, session/*, me, me/avatar, change-password, change-email/*, deactivate, logout, logout-all, sessions` |
| Platform | `platform/dashboard, settings, tenants, tenants/{id}/suspend|reactivate, plans, invoices, monitoring`; `backups/`, `audit-logs` |
| Company | `company/site, settings, logo, subscription`, `branches`, `staff` (+ `roles`), `customers` |
| Feedback | `reviews`, `support-tickets` |
| Fleet | `vehicles` (+ `images, blocks, set-status, transfer`), `vehicle-categories`, `availability` |
| Booking | `quotations`, `reservations` (+ `cancel`), `extras`, `pricing-rules` |
| Money | `payments` (+ `initiate, record, webhooks/monime`), `receipts`, `refunds` (+ `approve, reject, process`), `shifts` |
| Rental | `rentals/board`, `rentals/{reservation}/agreement`, `rental-agreements` (+ `sign, pdf`), `handovers/{reservation}`, `returns/{reservation}`, `inspections/{reservation}`, `damages`, `deposits/{reservation}` |
| Upkeep | `maintenance`, `maintenance-types`, `expenses`, `fleet-documents` |
| Insight | `dashboard`, `reports`, `reports/{key}` (`from, to, group, branch, allocate, export=csv|pdf`), `report-schedules` |
| Payroll | `payroll/structures, employees, runs, items/{id}/*, me` |
| Enquiries | `services`, `event-requests`, `catalogue-links`, `contact-messages` (+ `read, unread`), `site-feedback` (+ `read, unread`; `?site=platform|companies`), public `POST feedback/` and `tenants/{slug}/feedback/` |
| Notices | `notifications` (+ `unread-count, read-all, preferences`) |
| Public | `public/platform, plans, contact, tenants/{slug}/*, catalogue/{token}` |

## Withdrawals (`withdrawals.manage`)
- `GET /withdrawals/balance/`: available = rental money received minus rental refunds minus completed withdrawals
  (security deposits are not included)
- `GET /withdrawals/` (filters `status`, `method`, `search`), `GET /withdrawals/<id>/`
- `POST /withdrawals/` `{amount, method (bank|mobile_money|cash|other), destination, reference?, purpose?}`: refused
  above the available balance
- `POST /withdrawals/<id>/reverse/` `{reason}`: the record stays, the money becomes available again

## Plan and company lifecycle (platform administrator)
- `PATCH /platform/plans/<id>/`: a change to price, currency or billing period needs `reason` (and optional
  `effective_date`); when companies are on the plan it answers 409 `confirm_subscribers` until the request is
  repeated with `confirm_subscribers: true`. Every change is kept in the plan's price history; issued invoices keep
  their amount
- `POST /platform/plans/<id>/archive/` and `/restore/`; `DELETE /platform/plans/<id>/` only for a plan that was never
  used (otherwise 400, archive it); `GET /platform/plans/<id>/details/` (subscribers, revenue, price history)
- `POST /platform/plans/<id>/migrate/` `{to_plan}` previews, `{to_plan, confirm: true}` moves the companies; refused
  while any company has more than the new plan allows
- `POST /platform/tenants/<id>/suspend|reactivate|delete|restore/` (`reason` required for suspend and delete);
  `GET /platform/tenants/<id>/history/`. A deleted company comes back suspended
- `GET /public/tenants/<slug>/` answers 403 `tenant_suspended` or 410 `tenant_deleted` so the website can show the
  right page

## Platform revenue withdrawals (platform administrator only)
- `GET /platform/withdrawals/balance/`: subscription payments received minus completed withdrawals
- `GET /platform/withdrawals/`, `POST /platform/withdrawals/` `{amount, method, destination, reference?, purpose?}`,
  `POST /platform/withdrawals/<id>/reverse/` `{reason}`. Separate from a company's `/withdrawals/`: neither reads
  or changes the other. The system records a payout made outside it; it does not send money

## Plan features
`features` on a plan switches `payroll` and `reports` off for its companies (403 on direct API calls). A feature a
plan does not mention stays on.

## Analytics, company payment accounts, platform roles, proration
- `GET /platform/analytics/?range=today|7d|30d|90d|year|custom&from=&to=`: companies, MRR/ARR, revenue and payments in
  the period, subscribers and revenue per plan, trial conversion, companies near a limit, renewals, overdue
- `GET|PUT /monime/settings/` (company administrator) and `GET|PUT /monime/tenants/<id>/` (platform): a company's own
  Monime space. Token and webhook secret are stored encrypted and never returned. Give Monime
  `/api/v1/payments/webhooks/monime/<company-slug>/`; that address is checked with the company's own secret. A company
  without its own space still uses the platform's default one
- `GET|PATCH /platform/admins/`: platform permissions (`companies.manage`, `companies.delete`, `plans.manage`,
  `plans.pricing`, `finance.view`, `finance.withdraw`, `monime.manage`, `audit.view`). An administrator with no list set
  has all of them; only such an administrator can change the others
- Changing plan: unused paid time on the current plan is credited by the day against the new plan; a plan worth less
  than that credit starts when the paid time ends
- Company data (platform, permission `data.manage`): `GET /platform/data/` lists the manageable kinds (vehicles,
  branches, services); `GET /platform/data/?resource=&tenant=&q=` lists a company's rows and its deleted ones;
  `PATCH /platform/data/<kind>/<id>/` `{changes, reason}` edits whitelisted fields; `DELETE` needs a reason and keeps a
  copy; `POST /platform/data/restore/<deleted-id>/` restores it. Every change is audited with before and after values.
  Records that bookings depend on cannot be deleted. Bookings, payments and invoices are not editable here.
- `POST /platform/admins/` `{email, full_name, template: super|support|finance}` (or `permissions`) adds platform staff with a
  one-time temporary password (returned once, must be changed at first sign-in). Company data also covers customers,
  staff (name, phone, active) and booking notes; these are corrected but never deleted.

## Platform console secret address
- `POST /gate/open/` (public, 6/hour per address): returns `{secret}` once, 32 random letters and digits. The console is
  served only at `/<secret>/...` (for example `/<secret>/login`, `/<secret>/platform/companies`); the web app sends the
  secret in `X-Platform-Gate` on every API call. Without a live secret `/api/v1/platform/*` answers 404, a platform
  administrator cannot sign in or refresh a session, and `/platform/...` pages are 404.
- Only a keyed hash is stored (`accounts.PlatformGate`). A secret expires after `PLATFORM_GATE_MINUTES` (240) and is revoked
  on sign-out. At most `PLATFORM_GATE_MAX_OPEN` (20) secrets are live at once; `PLATFORM_GATE_RATE` sets the request limit.
  `PLATFORM_GATE_REQUIRED` must stay true in production.
- The secret is an extra barrier only: the administrator's password, lockout and optional authenticator code still apply.
