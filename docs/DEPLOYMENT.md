# Deployment (no Docker)

## Free hosting on Render (https://ntscarrental.onrender.com)
`render.yaml` and `build.sh` set up **one** free web service: Django serves the built website, the API and live
notifications from the same address.

1. Put the project in a private GitHub repository. Check that `backend/.env` is **not** in it (`.gitignore`
   excludes it).
2. In Render choose **New > Blueprint** and select the repository. The service is named `ntscarrental`. If that
   name is taken, Render gives another address: change `FRONTEND_BASE_URL` in the dashboard and `SITE_URL` in
   `backend/config/settings.py`.
3. `render.yaml` lists every setting. Enter the secrets Render asks for, copying from your `backend/.env`:
   - Needed: `DATABASE_URL` (Neon **pooled** string), `BREVO_*`, `CLOUDINARY_*`.
   - For backups: `R2_*`, `BACKUP_ENCRYPTION_KEY`, `DIRECT_DATABASE_URL`.
   - Leave `REDIS_URL` empty unless you use it.
   - Not asked for; add under Environment when you need them: `MONIME_ACCESS_TOKEN`, `MONIME_SPACE_ID`,
     `MONIME_WEBHOOK_SECRET` and `MONIME_AMOUNT_UNIT` (online payments), `RESTORE_DATABASE_URL` (restoring a
     backup) and `GOOGLE_OAUTH_CLIENT_ID` (Google sign-in; in Google Cloud add the site's address as an
     authorised JavaScript origin of that client).

   Do not copy the local values of `DJANGO_*`, `CORS_ALLOWED_ORIGINS` or `FRONTEND_BASE_URL`: the file sets the
   hosted ones.
4. Deploy. The build compiles the website, installs the backend and runs the database migrations.
5. Free services have no shell, so create the platform administrator from your own computer with `backend/.env`
   pointing at the same Neon database: `.venv\Scripts\python manage.py createsuperuser`.
6. Open `/login`, then set the contact email under Settings.

Set for you on Render: only `https://ntscarrental.onrender.com` may call the API (CORS, CSRF trusted origins,
an Origin check on every change), content security policy, HTTPS and HSTS, strict same-site cookies, email links
on that address.

Limits of the free plan:
- The service sleeps after 15 minutes without visitors and takes about a minute to wake.
- There is no background worker. Emails are sent while the request waits, and scheduled jobs (expiring unpaid
  bookings, reminders, scheduled reports) run inside the web process, **only while it is awake**.
- Nothing written to disk is kept. Data lives in Neon and files in Cloudinary.
- Database backups to R2 need `pg_dump`, which may not be on Render's Python image: not tested.
- `TRUSTED_PROXY_COUNT=1` has not been checked on Render. After the first sign-in, compare the IP address in the
  audit log with your real one; if it differs, every visitor shares one rate limit and the number must change.

## Running on your own server
| Process | Command (from `backend/`) | How many |
|---|---|---|
| Web and WebSockets | `daphne -b 127.0.0.1 -p 8000 config.asgi:application` | one or more, each on its own port |
| Background worker | `celery -A config worker -l info` (on Windows add `--pool=solo`) | one or more |
| Scheduler | `celery -A config beat -l info` | **exactly one** |
| Reverse proxy | nginx, Caddy or IIS: HTTPS, serves the frontend, forwards to daphne | one |
| Redis | cache, rate limits, task queue, live notifications | one |
| PostgreSQL | Neon | |

Run each under a service manager that restarts it (systemd on Linux; Windows Services, for example with NSSM).
Do not use `manage.py runserver` in production.

Without Redis the app starts, but rate limits and lockouts are per process, background tasks run inside the
web request, nothing is scheduled, and live notifications work with one web process only.

## First release
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```
Fill in `.env` (every setting is explained there). Production essentials: `DJANGO_DEBUG=false`, a random
`DJANGO_SECRET_KEY` of 50+ characters, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `FRONTEND_BASE_URL`,
`DATABASE_URL` (Neon **pooled**), `DIRECT_DATABASE_URL` (unpooled), `DB_CONN_MAX_AGE=0`, `REDIS_URL`,
`TRUSTED_PROXY_COUNT=1`, `BREVO_*`, `CLOUDINARY_*`.

```powershell
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py check --deploy
.venv\Scripts\python manage.py createsuperuser
.venv\Scripts\python manage.py backup_access admin@example.com
cd ..\frontend
npm ci
npm run build
```
`check --deploy` should report no `rental.W*` warnings.

## Reverse proxy
Serve `frontend/dist` and forward the rest. Frontend and API must share one site. nginx example:
```nginx
server {
    listen 443 ssl;
    server_name rentalplatform.example;
    client_max_body_size 12m;
    root /srv/rental/frontend/dist;

    location /assets/ { add_header Cache-Control "public, max-age=31536000, immutable"; }
    location / {
        try_files $uri /index.html;
        add_header Cache-Control "no-cache";
        add_header X-Content-Type-Options nosniff;
        add_header Referrer-Policy strict-origin-when-cross-origin;
        add_header Content-Security-Policy "default-src 'self'; img-src 'self' https://res.cloudinary.com data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'";
    }
    location ~ ^/(api/|sitemap\.xml) {
        proxy_pass http://app;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
    location /ws/ {
        proxy_pass http://app;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 1h;
    }
}
upstream app { server 127.0.0.1:8000; }   # add more daphne ports here to scale
```
This configuration has not been run against this project; test it on a staging server first. With nginx serving
the frontend as above, Django does not write page content or titles into the HTML; to keep that, forward `/` to
Django too.

## Outside services
- **Monime webhook** (booking and subscription payments): `https://<host>/api/v1/payments/webhooks/monime/`. Set `MONIME_AMOUNT_UNIT` only after
  confirming it with a real sandbox payment.
- **Brevo:** verify the sender domain.
- **Backups:** see [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md).

## Monitoring
- `GET /api/v1/health/` the process is up. `GET /api/v1/health/ready/` database and cache answer (503 if not).
- Logs go to standard output with time and level; collect them through the service manager.
- Alert on: readiness failing, `ERROR` lines, backup failure emails.
- The platform's System health screen shows request counts, response times and errors for 30 days. It sends no
  alerts, and no outside error-tracking service is connected.

## Updating
1. Take a backup (`manage.py run_backup`).
2. Get the new code, `pip install -r requirements.txt`, `npm ci && npm run build`.
3. `manage.py migrate`, then restart web, worker and scheduler.
4. Check `/api/v1/health/ready/` and sign in once.

Rolling back code does not undo migrations. Restore from the backup if a migration must be reversed.

## Go-live checklist
- [ ] `check --deploy` clean, and [SECURITY.md](SECURITY.md) "Before going live" done
- [ ] One real sandbox payment for a booking and one for a subscription, including the webhook
- [ ] Google sign-in tried, if switched on
- [ ] Real emails received: sign-up code, receipt, scheduled report
- [ ] An image and a private document uploaded and opened
- [ ] One backup taken and restored into the recovery database
- [ ] Concurrency test run against a throwaway PostgreSQL (`TEST_DATABASE_URL`)
- [ ] Platform legal pages replaced with reviewed text
