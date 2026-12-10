# NTS Car Rental System

A car rental booking and management platform for many companies. It has a central website, a booking website and
management system for each company, and accounts for their customers. Companies cannot see each other's data.

- **Backend:** Django and Django REST Framework (`backend/`), live notifications with Channels and Daphne
- **Frontend:** React, TypeScript, Vite and Tailwind CSS (`frontend/`)
- **Services:** Neon PostgreSQL, Cloudinary (images and documents), Brevo (email), Monime (online payments),
  Cloudflare R2 (backups); Redis and Celery are optional
- **Hosting:** Render, planned address https://ntscarrental.onrender.com
- No Docker.

**Status:** built and tested on a development machine. **Not yet deployed, and not yet proven with the real
outside services**: see "Before real use".

## Documentation
| | |
|---|---|
| [Deployment](docs/DEPLOYMENT.md) | Render, running on your own server, updates, go-live checklist |
| [Architecture](docs/ARCHITECTURE.md) | components, tenancy, data relationships |
| [Roles and permissions](docs/ROLES.md) | who can do what |
| [API integration](docs/API.md) | how the frontend talks to the backend |
| [Security](docs/SECURITY.md) | controls, tests, known gaps |
| [Backup and recovery](docs/BACKUP_AND_RECOVERY.md) | setup, restore, drills |
| [Build history](docs/HISTORY.md) | notes from each build phase |

## Who uses it
| Who | Where |
|---|---|
| Visitors | The main website `/` and each company website `/rentals/<company>` |
| Customers | Their account at `/rentals/<company>/account` |
| Company staff | The company system at `/company` (administrator, branch manager, rental agent, cashier, fleet officer, accountant, mechanic) |
| Platform administrator | `/platform` |

The main website shows no sign-in link: five quick clicks on the same empty space open the platform sign-in page
(`/login` also works directly). Company websites show Sign in and Register.

## Features
**Websites**
- Company registration, branding, vehicle listings, services, event enquiries and a QR catalogue
- Contact forms on the main and company websites
- Customer reviews on company websites (one per returned booking, shown with the first name)
- Google sign-in on every sign-in page, platform administrator included (appears once `GOOGLE_OAUTH_CLIENT_ID` is
  set). It signs in existing accounts and registers customers only, and still asks for the authenticator code
- Pages such as the home page and legal pages are also written into the HTML by the server, and anonymous public
  data is cached for 30 seconds
- Terms of Use and Privacy Policy; customers must tick that they agree before creating an account with the form
- NTS Car Rental System name and logo on the main website and the system
- Search engine support: page titles, descriptions, link previews, structured data, `sitemap.xml`, `robots.txt`

**Rentals**
- Branches, staff and role permissions, customers with private driver documents
- Fleet, availability, pricing rules and extras, quotes, reservations and holds
- Office payments, Monime online payments, receipts, refunds, cashier shifts
- Withdrawals: the administrator, or staff given the withdrawals permission, record money taken out of rental
  payments received (deposits excluded). The balance is checked on the server, every withdrawal is kept, can be
  reversed with a reason but never deleted, and is written to the audit log. The system records the payout; it does
  not send money
- E-signed agreements, handover, return, inspection, damage, deposit ledger and disputes
- Maintenance, expenses and fleet document reminders
- Payroll and payslips

**Accounts**
- The same email address can register separately with different companies
- Two-factor sign-in (authenticator app and backup codes) is never required: staff, company administrators and the
  platform administrator switch it on or off under Account, and the change applies from the next sign-in
- One staff account can hold several roles and switch between them from the account menu. Only the role in use
  grants anything. Customers and the platform administrator have one role each

**Plans and billing**
- Companies pay for their plan online through Monime, or the platform administrator records money received
- Renewal invoices seven days ahead; plan limits on vehicles, branches, staff and file storage
- A company is suspended automatically when its free trial ends unpaid or its paid time has run out for 3 days (an
  hourly job). Its staff and customers are blocked; the company administrator can still open Billing to pay, and a
  confirmed payment lifts that suspension. A suspension by the platform administrator is never lifted by payment.
  Changing plan starts at once and unused time is not credited;
  storage counts company files uploaded from now on (not profile pictures)

**Management**
- Company settings (currency, tax, hold time, minimum driver age, late grace period, fuel price, payment needed to
  confirm, time zone) and logo upload. The currency locks after the first booking, expense or salary
- Support tickets between customers and the company, and replies to or hiding of reviews
- Audit log screen for the platform and for each company
- Platform maintenance mode and a default currency for new companies (USD unless you change it)
- System health screen: request counts, response times and errors, kept 30 days (no alerts are sent)
- Dashboards, 16 reports with CSV and PDF export, scheduled report emails
- Website messages inbox: the platform administrator sees the main website's, each company administrator sees
  their own company's
- Live and email notifications
- Encrypted backups with verification and restore
- Audit log, rate limits, protection against repeated submissions, health checks

**Interface**
- Works on phones and computers, light and dark themes, profile pictures
- Loading indicators built on the NTS Car Rental System logo, and a signing-out screen that stays until the server has
  ended the session
- Signing out returns you to your company's website (the main website for the platform administrator), and every
  sign-in and account form has a button to that website
- Website feedback: visitors rate and comment on the main website or a company website. The platform administrator
  reads all of it (Feedback page); a company administrator reads their own company's
- WhatsApp chat button and contact card on the main website and on each company website (set the number under
  Settings / Website settings), with the first message already written
- Page search on every navigation bar (Ctrl+K) that opens a panel over the page
- A real colour picker for a company's two brand colours; they tint the company's whole website and system, and
  inside a company's area only the company's own name, logo and colours show, never the platform's
- Every button that starts a request shows the logo turning inside a ring until it finishes
- Installable as an app (PWA) on Android, iPhone/iPad (Share, Add to Home Screen) and computers, with an offline page; a company's website installs under the company's own name,
  colour and logo. Search engines get server-written titles, descriptions, a sitemap and structured data
- Emails carry the sender's own name, logo, colour and contact details: the platform's, or the company's
- A 3D car on the public and sign-in pages (plain WebGL) and animations that respect the reduced-motion setting

## Run it on your computer
Needs Python 3.13 and Node 22 or newer. Run these from the project folder.
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```
Skip the last line if you already have a `.env`: it would overwrite it. In `backend/.env` set at least:

| Setting | Local value |
|---|---|
| `DJANGO_DEBUG` | `true` |
| `DJANGO_SECRET_KEY` | any long random text |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` |
| `CORS_ALLOWED_ORIGINS` | empty |
| `FRONTEND_BASE_URL` | `http://localhost:5173` (links in emails use it) |
| `DATABASE_URL` | your Neon string, or empty to use a local SQLite file |

Then:
```powershell
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py createsuperuser
.venv\Scripts\python manage.py runserver
```
In a second terminal:
```powershell
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. Without a Brevo key no email is sent; without Cloudinary keys uploads do not work.

## Test
From `backend/`:
```powershell
.venv\Scripts\python -m pytest
```
Tests use `config/settings_test.py`, so no live service or credential is touched. Set `TEST_DATABASE_URL` to a
**throwaway** PostgreSQL to also run the two PostgreSQL concurrency tests; they are skipped otherwise.

From `frontend/`:
```powershell
npm run build
npm run lint
```
There are no automated frontend tests.

## Host it on Render
[`render.yaml`](render.yaml) and [`build.sh`](build.sh) set up one free web service that serves the website, the
API and live notifications from the same address.

1. Put the project in a private GitHub repository. `backend/.env` must not be in it.
2. In Render choose **New > Blueprint** and select the repository.
3. Enter the secrets Render asks for (database, Brevo, Cloudinary, and R2 when you have it).
   The `MONIME_*` keys, `GOOGLE_OAUTH_CLIENT_ID` and `RESTORE_DATABASE_URL` are not asked for: add them later
   under Environment.
4. After the first deploy, if there is no platform administrator yet, create one from your computer (free Render
   has no shell), with `backend/.env` pointing at the same database: `manage.py createsuperuser`.
5. Sign in at `/login` and set the contact email under Settings.

The free service sleeps after 15 minutes without visitors, and scheduled jobs run only while it is awake. Full
details and limits are in [Deployment](docs/DEPLOYMENT.md).

## Before real use
- **Never tried against the real service:** Render deployment, Monime booking and subscription payments (amount
  unit unconfirmed, whether it accepts your plan currency unknown, no refund API), Brevo email, Cloudinary uploads,
  Google sign-in, Redis and Celery, Cloudflare R2, `pg_dump`/`pg_restore` (may be missing on free Render, so
  backups may not run there)
- **Database:** run `manage.py migrate` before using this version (Render's build does it on deploy)
- **Secret key:** two-factor secrets are encrypted with a key made from `DJANGO_SECRET_KEY`. Changing it breaks
  two-factor sign-in until each account is reset (`manage.py reset_two_factor <email>`)
- **Legal:** have the Terms of Use and Privacy Policy reviewed; four other legal pages still have no text
- **Testing:** no load test, no independent penetration test
- **Check after deploying:** that the audit log records visitors' real IP addresses (`TRUSTED_PROXY_COUNT`)

## Remaining work
- Four legal pages have no text yet: payment and refund, cookies, security, data protection
- No automated frontend tests
- No alerts when an error is recorded; the System health screen has to be opened
- No automated data-retention or deletion job
