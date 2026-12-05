# Security

## What protects what
| Area | Control |
|---|---|
| Company isolation | Every tenant row is queried through the caller's company; branch roles are pinned to their branch. Foreign ids return 403/404. |
| Sign-in | Argon2 hashes, lockout per email, rate limits per address, generic errors, first-login password change, email verification, optional two-factor for staff and administrators (secret encrypted, backup codes hashed). |
| Roles | A person with several roles has only the permissions of the one in use; switching is server-side and audited. |
| Sessions | 15-minute access token in memory; rotating refresh token in an httpOnly SameSite=Strict cookie plus a custom header. Password change or reset signs out every other session (an access token already issued lives out its 15 minutes). |
| Money | Server-side prices, Decimal, row locks, idempotency keys that refuse reuse for a different request, signed and de-duplicated webhooks. |
| Files | Real image decoding, size and dimension limits, private documents only through short-lived signed links. |
| Responses | CSP and `no-store` on the private API, `X-Frame-Options: DENY`, nosniff, HSTS in production. |
| Exposure | Django admin and API docs are off unless enabled. Oversized requests are refused. |
| Records | Append-only audit log (a database trigger on PostgreSQL blocks edits). |
| Backups | See [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md). |

## Before going live
Run this with production settings and clear every `rental.W*` warning:
```powershell
.venv\Scripts\python manage.py check --deploy
```
- `DJANGO_DEBUG=False`, a long random `DJANGO_SECRET_KEY`, real `DJANGO_ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS`.
- `REDIS_URL` set, so rate limits and lockouts are shared by all processes.
- `TRUSTED_PROXY_COUNT` = the number of reverse proxies in front of Django (usually 1). Too low: every visitor
  shares one limit. Too high: visitors can forge their address.
- Keep `DJANGO_SECRET_KEY` unchanged: two-factor secrets are encrypted with a key made from it.
- When Django serves the built website (as on Render) it sets the page security headers itself. If a reverse proxy
  serves the frontend instead, add HTTPS only, a request-size limit (about 12 MB) and these headers there:
  `Content-Security-Policy: default-src 'self'; img-src 'self' https://res.cloudinary.com data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'`
  (for Google sign-in also allow `https://accounts.google.com/gsi/` as in `page_policy()` in
  `backend/apps/core/middleware.py`; test before enforcing),
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`.
- Frontend and API on the same site, or the session cookie is not sent.
- Rotate any credential that has ever been shared outside `.env`.

## How it is tested
`apps/core/tests/test_security.py` walks every API route: signed-out visitors, another company's
administrator and other customers are tried against real record ids, with a control proving the owner does get
through. A new public route fails the test until it is added to the `PUBLIC` list on purpose.

## Known gaps
- No independent penetration test.
- Two-factor sign-in is optional, not enforced. Google sign-in has not been tried against Google.
- Python dependencies have not been scanned (`pip-audit`); `npm audit` was clean on 2026-12-04.
- Concurrency (double booking) has not been load-tested against PostgreSQL.
- No automated data-retention or deletion job (error and request records are pruned after 30 days).
- Recorded errors raise no alert.
- Account lockout can be used to keep a known email out for 15 minutes at a time.
