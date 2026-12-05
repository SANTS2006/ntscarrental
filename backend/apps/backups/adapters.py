"""Where backups are stored (Cloudflare R2) and how the database is dumped, checked and restored.

PostgreSQL uses pg_dump / pg_restore (custom format). SQLite is supported for local development and tests.
Database passwords are passed in the environment, never on the command line.
"""
import os
import shutil
import sqlite3
import subprocess
from urllib.parse import parse_qs, unquote, urlsplit

import boto3
from botocore.config import Config
from django.conf import settings
from django.db import connection

TOOL_TIMEOUT = 60 * 60


class BackupError(Exception):
    """A backup or restore step failed. Messages never contain credentials."""


# ------------------------------------------------------------------ storage
class R2Storage:
    def __init__(self):
        if not all([settings.R2_ACCOUNT_ID, settings.R2_ACCESS_KEY_ID, settings.R2_SECRET_ACCESS_KEY, settings.R2_BUCKET]):
            raise BackupError("Cloudflare R2 is not configured.")
        self.bucket = settings.R2_BUCKET
        self.client = boto3.client(
            "s3", endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=settings.R2_ACCESS_KEY_ID, aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
            region_name="auto", config=Config(signature_version="s3v4", retries={"max_attempts": 3}))

    def put(self, path, key):
        self.client.upload_file(str(path), self.bucket, key)

    def get(self, key, path):
        self.client.download_file(self.bucket, key, str(path))

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def url(self, key, expires_in):
        return self.client.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key},
                                                  ExpiresIn=expires_in)


def get_storage():
    return R2Storage()


def storage_configured() -> bool:
    return all([settings.R2_ACCOUNT_ID, settings.R2_ACCESS_KEY_ID, settings.R2_SECRET_ACCESS_KEY, settings.R2_BUCKET])


# ------------------------------------------------------------------ database
def engine() -> str:
    return connection.vendor


def pg_parts(url: str) -> tuple[list, dict, tuple]:
    """URL -> (connection arguments, environment with password, identity of the target database)."""
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql") or not parts.hostname or not parts.path.strip("/"):
        raise BackupError("The database URL is not a PostgreSQL URL.")
    database = parts.path.strip("/")
    args = ["--host", parts.hostname, "--port", str(parts.port or 5432), "--dbname", database]
    if parts.username:
        args += ["--username", unquote(parts.username)]
    env = {**os.environ, "PGSSLMODE": parse_qs(parts.query).get("sslmode", ["require"])[0]}
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    # Neon's pooled and direct hosts are the same database: ignore the "-pooler" suffix when comparing.
    identity = (parts.hostname.replace("-pooler", "").lower(), parts.port or 5432, database)
    return args, env, identity


def live_url() -> str:
    """pg_dump needs a direct (unpooled) connection; DIRECT_DATABASE_URL is preferred."""
    return settings.DIRECT_DATABASE_URL or settings.DATABASE_URL_RAW


def _run(command: list, env: dict) -> None:
    try:
        done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=TOOL_TIMEOUT)
    except FileNotFoundError:
        raise BackupError(f"{os.path.basename(command[0])} was not found. Install the PostgreSQL client tools.")
    except subprocess.TimeoutExpired:
        raise BackupError("The database tool timed out.")
    if done.returncode != 0:
        raise BackupError(f"{os.path.basename(command[0])} failed: {done.stderr.strip()[-300:]}")


def dump(path) -> None:
    if engine() == "postgresql":
        args, env, _ = pg_parts(live_url())
        _run([settings.PG_DUMP_PATH, "--format=custom", "--no-owner", "--no-privileges", "--file", str(path), *args], env)
    elif engine() == "sqlite":
        connection.ensure_connection()
        target = sqlite3.connect(path)
        try:
            connection.connection.backup(target)
        finally:
            target.close()
    else:
        raise BackupError(f"Backups are not supported for {engine()}.")


def check_dump(path, kind: str) -> None:
    """Prove the decrypted dump is a readable database archive."""
    if kind == "postgresql":
        _run([settings.PG_RESTORE_PATH, "--list", str(path)], dict(os.environ))
        return
    db = sqlite3.connect(path)
    try:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
        tables = db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        raise BackupError("The dump is not a readable database.") from exc
    finally:
        db.close()
    if result != "ok" or tables == 0:
        raise BackupError("The dump failed the database integrity check.")


def target_is_live(target: str, kind: str) -> bool:
    if kind == "postgresql":
        _, _, wanted = pg_parts(target)
        return any(pg_parts(url)[2] == wanted for url in (settings.DIRECT_DATABASE_URL, settings.DATABASE_URL_RAW) if url)
    live = str(connection.settings_dict["NAME"])
    return os.path.abspath(target) == os.path.abspath(live)


def restore(path, target: str, kind: str) -> None:
    if kind == "postgresql":
        args, env, _ = pg_parts(target)
        _run([settings.PG_RESTORE_PATH, "--clean", "--if-exists", "--no-owner", "--no-privileges", "--exit-on-error",
              *args, str(path)], env)
    else:
        shutil.copyfile(path, target)
