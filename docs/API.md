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
`public/tenants/<slug>/`.

Browsers may only change data from the site's own address (or one listed in `CORS_ALLOWED_ORIGINS`); anything
else gets 403 `cross_origin`.

## Conventions
- Errors: `{"error": {"code", "message", "details"}}`. For field errors read `details`.
- Lists: `{"count", "next", "previous", "results"}`, 25 per page, `?page=2`. See `frontend/src/lib/paging.tsx`.
- Money is a string with two decimals. Times are ISO 8601; the company's time zone decides calendar days.
- `Idempotency-Key` (max 64 characters) on `reservations/`, `payments/record/`, `refunds/`: use one new key per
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

Not provided by the API, so the interface has no screen for them: audit-log listing, support tickets, reviews,
logo upload, company operational settings, role definitions (copied into
`frontend/src/pages/company/permissions.ts`).

## Endpoints
| Area | Paths (under `/api/v1/`) |
|---|---|
| Health | `health/`, `health/ready/` |
| Account | `auth/login, google, register, verify-email, resend-code, password-reset/*, session/*, me, me/avatar, change-password, change-email/*, deactivate, logout, logout-all, sessions` |
| Platform | `platform/dashboard, settings, tenants, tenants/{id}/suspend|reactivate, plans`; `backups/` |
| Company | `company/site`, `branches`, `staff`, `customers` |
| Fleet | `vehicles` (+ `images, blocks, set-status, transfer`), `vehicle-categories`, `availability` |
| Booking | `quotations`, `reservations` (+ `cancel`), `extras`, `pricing-rules` |
| Money | `payments` (+ `initiate, record, webhooks/monime`), `receipts`, `refunds` (+ `approve, reject, process`), `shifts` |
| Rental | `rentals/board`, `rentals/{reservation}/agreement`, `rental-agreements` (+ `sign, pdf`), `handovers/{reservation}`, `returns/{reservation}`, `inspections/{reservation}`, `damages`, `deposits/{reservation}` |
| Upkeep | `maintenance`, `maintenance-types`, `expenses`, `fleet-documents` |
| Insight | `dashboard`, `reports`, `reports/{key}` (`from, to, group, branch, allocate, export=csv|pdf`), `report-schedules` |
| Payroll | `payroll/structures, employees, runs, items/{id}/*, me` |
| Enquiries | `services`, `event-requests`, `catalogue-links`, `contact-messages` (+ `read, unread`) |
| Notices | `notifications` (+ `unread-count, read-all, preferences`) |
| Public | `public/platform, plans, contact, tenants/{slug}/*, catalogue/{token}` |
