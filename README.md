# NTSCARRENTAL

A car rental management platform for many companies: a central website, each company's own booking website and
management system, and customer accounts. Django REST backend (`backend/`), React and TypeScript frontend
(`frontend/`). No Docker.

**Status:** all 20 planned phases are built. It is **not yet proven in production**: see "Before real use".

## Documentation
| | |
|---|---|
| [Deployment](docs/DEPLOYMENT.md) | processes, reverse proxy, updates, go-live checklist |
| [Architecture](docs/ARCHITECTURE.md) | components, tenancy, data relationships |
| [Roles and permissions](docs/ROLES.md) | who can do what |
| [API integration](docs/API.md) | how the frontend talks to the backend |
| [Security](docs/SECURITY.md) | controls, tests, known gaps |
| [Backup and recovery](docs/BACKUP_AND_RECOVERY.md) | setup, restore, drills |
| [Build history](docs/HISTORY.md) | notes from each phase |

## Install and run locally
Needs Python 3.13 and Node 22 or newer.
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```
Fill in `.env` (at least `DJANGO_SECRET_KEY`; `DJANGO_DEBUG=true` for local work). Without `DATABASE_URL`,
SQLite is used. Then:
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
The site is at http://localhost:5173 and platform sign-in at `/login`.

## Test
```powershell
cd backend
.venv\Scripts\python -m pytest
```
Tests use `config/settings_test.py`: no live service or credential is touched. Set `TEST_DATABASE_URL` to a
**throwaway** PostgreSQL to also run the two PostgreSQL concurrency tests.
```powershell
cd frontend
npm run build
npm run lint
```

## Hosting
Free hosting on Render at https://ntscarrental.onrender.com: see [Deployment](docs/DEPLOYMENT.md).

## Implemented
- Terms of Use and Privacy Policy, agreed to at sign-up (not asked of Google sign-ups, and none is recorded)
- NTSCARRENTAL name and logo; page titles, descriptions, link previews, structured data, sitemap and robots.txt
  written by the server
- Company registration, branding, websites and search-engine basics
- Branches, staff, role permissions, customers with private driver documents
- Fleet, availability, pricing rules, quotes, reservations, holds
- Office payments, Monime online payments (unverified), receipts, refunds, cashier shifts
- E-signed agreements, handover, return, inspection, damage, deposit ledger and disputes
- Maintenance, expenses, fleet document reminders
- Payroll and payslips
- Services, event enquiries, QR catalogue
- Contact forms on the main and company websites, with a Messages inbox for the platform administrator and each
  company administrator
- Live and email notifications
- Dashboards, 16 reports with CSV and PDF export, scheduled report emails
- Encrypted backups with verification and restore
- Audit log, rate limits, idempotency, health checks
- The main website shows no sign-in link: five quick clicks on the same empty space open the platform sign-in
  page (`/login` also works directly). Company websites show Sign in and Register
- Responsive interface for the public sites, customer account, company console and platform console, including
  password reset, change email, account deactivation, staff editing, vehicle photos, blocks and transfers
- Light and dark themes, profile pictures, a 3D car on the public and sign-in pages (plain WebGL, no 3D
  library or model files) and scroll and card animations that respect the reduced-motion setting

## Before real use
Never exercised against the real service: Monime payments (amount unit unconfirmed, no refund API), Brevo,
Cloudinary uploads, Google sign-in, Redis and Celery, Cloudflare R2, `pg_dump`/`pg_restore`. The reverse proxy
example is untested. No load test, penetration test or frontend automated tests.

## Remaining work
- Google sign-in button (needs a client ID and a content security policy entry)
- Company settings (tax, currency, hold time, minimum age, fuel price) and logo upload: no API yet
- Subscription billing and plan limits
- Audit-log viewer: events are recorded, but no API lists them
- Reviews and support tickets: no API yet; customers are shown the company's contact details
- Payment and company search only narrow the page on screen: the API has no text search for them
- The platform settings `default_currency` and `maintenance_mode` are stored but nothing reads them
- The role table on the staff page copies `rbac.py` (`frontend/src/pages/company/permissions.ts`): update both
  together
- The "convert request" dialog lists every vehicle; the server rejects one that is not free
- A booking paid except for its deposit shows balance 0 but stays "Awaiting payment"
- Vehicles without photos show an illustration
- One email address can belong to only one company (decision needed)
- 3D visuals; server-side rendering or prerendering; frontend tests
- Two-factor sign-in; caching of public pages; error tracking and metrics; load testing
- Legal review of the Terms and Privacy Policy; text for the other four legal pages
