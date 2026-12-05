# Backup and disaster recovery

## What is backed up
The PostgreSQL database (all companies). Files in Cloudinary (vehicle photos, private documents) are **not**
included; they are kept by Cloudinary. Check Cloudinary's own backup settings.

## One-time setup
1. Create a private Cloudflare R2 bucket and an API token limited to that bucket (read and write).
2. Generate an encryption key of at least 32 random characters:
   ```powershell
   .venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   **Store a copy somewhere outside the server (password manager). Without it no backup can be read.**
3. Fill in `R2_*`, `BACKUP_ENCRYPTION_KEY`, `DIRECT_DATABASE_URL` (Neon's unpooled string) and
   `RESTORE_DATABASE_URL` (an empty Neon branch or database that is NOT the live one) in `backend/.env`.
4. Install the PostgreSQL client tools, at least the same major version as the server. If they are not on
   `PATH`, set `PG_DUMP_PATH` and `PG_RESTORE_PATH` to the full paths.
5. Apply migrations, then grant backup access (being a platform admin is not enough):
   ```powershell
   .venv\Scripts\python manage.py backup_access admin@example.com
   ```

## Schedule
Celery beat runs a backup every `BACKUP_INTERVAL_HOURS` (default 24). Without Celery, schedule this with
Windows Task Scheduler or cron:
```powershell
.venv\Scripts\python manage.py run_backup
```

## What "verified" means
Dumped, encrypted (AES-256-GCM), uploaded, **downloaded again**, checksum matched, decrypted, and readable by
`pg_restore --list`. Anything else is "failed" and platform admins with backup access are emailed.
Files older than `BACKUP_RETENTION_DAYS` are removed, but never the newest verified one, and only after a
successful scheduled run.

## Recovery procedure
The application never restores over the live database.
1. If the application is running, put it in maintenance or stop the web, worker and beat processes so no new
   data is written to the database you are about to abandon.
2. Make sure the recovery database in `RESTORE_DATABASE_URL` is the one you intend. Its objects are replaced.
3. Restore, either from Platform > Backups (password and typed confirmation) or on the server:
   ```powershell
   .venv\Scripts\python manage.py restore_backup <backup-id> --confirm "RESTORE <first-8-of-id>"
   ```
   A safety backup of the current database is taken first. If the live database is unreadable, add
   `--skip-safety-backup`.
4. Check the restored data (counts of companies, vehicles, reservations, payments; newest records).
5. Point `DATABASE_URL` and `DIRECT_DATABASE_URL` at the restored database, run `manage.py migrate`, restart.
6. Record what happened. Restore attempts are in the audit log of the database that was live at the time.

If the whole server is lost, the backup history is lost with it. List the objects under `backups/` in the R2
bucket, download the newest, and decrypt it with the same key:
```powershell
.venv\Scripts\python -c "import os, config.settings; from apps.backups.crypto import decrypt_file; decrypt_file('backup.enc', 'backup.dump', os.environ['BACKUP_ENCRYPTION_KEY'])"
pg_restore --no-owner --no-privileges --dbname "<target-url>" backup.dump
```
(Run from the `backend` folder; importing the settings loads `.env`. Delete `backup.dump` afterwards: it is
unencrypted.)

## Recovery drill (do this monthly)
1. Re-verify the newest backup (Platform > Backups > Re-verify).
2. Restore it into the recovery database and check the data.
3. Note the date, how long it took, and any problem.

A backup that has never been restored is not proven. **As of writing, the PostgreSQL and R2 paths have only been
tested with stand-ins; run the drill once before relying on them.**
