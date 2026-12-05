import shutil
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.backups import adapters, crypto, services
from apps.backups.models import Backup, Restore
from apps.tenants.models import Tenant

PW = "Str0ng-Pass-Phrase!"
KEY = "unit-test-backup-key-0123456789-abcdefghij"


class FolderStorage:
    """Stands in for R2: real files in a temporary folder."""

    def __init__(self, root: Path):
        self.root = root

    def _p(self, key):
        return self.root / key.replace("/", "_")

    def put(self, path, key):
        shutil.copyfile(path, self._p(key))

    def get(self, key, path):
        shutil.copyfile(self._p(key), path)

    def delete(self, key):
        self._p(key).unlink()

    def url(self, key, expires_in):
        return f"https://r2.test/{key}?expires={expires_in}"


@pytest.fixture
def store(settings, tmp_path, monkeypatch):
    settings.BACKUP_ENCRYPTION_KEY = KEY
    settings.R2_ACCOUNT_ID = settings.R2_ACCESS_KEY_ID = settings.R2_SECRET_ACCESS_KEY = settings.R2_BUCKET = "x"
    box = tmp_path / "bucket"
    box.mkdir()
    storage = FolderStorage(box)
    monkeypatch.setattr(adapters, "get_storage", lambda: storage)
    return storage


@pytest.fixture
def admin(transactional_db):
    Tenant.objects.create(name="Marker Company", slug="marker", country="SL")
    return User.objects.create_user("root@p.test", PW, full_name="Root", role=Role.PLATFORM_ADMIN, can_manage_backups=True)


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def take(user=None, kind="manual"):
    return services.execute(services.start(kind=kind, user=user))


# ---------------------------------------------------------------- encryption
def test_encryption_round_trip_and_tamper_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(crypto, "CHUNK", 1000)
    plain, sealed, back = tmp_path / "p", tmp_path / "s", tmp_path / "b"
    for size in (0, 999, 1000, 1001, 5000):
        plain.write_bytes(bytes(range(256)) * (size // 256) + b"x" * (size % 256))
        crypto.encrypt_file(plain, sealed, KEY)
        crypto.decrypt_file(sealed, back, KEY)
        assert back.read_bytes() == plain.read_bytes()
    original = sealed.read_bytes()
    one_chunk_short = original[: len(original) - (4 + 16 + len(plain.read_bytes()) % 1000 or 4 + 16 + 1000)]
    flipped = original[:-1] + bytes([original[-1] ^ 1])
    for bad in (flipped, original[:-5], one_chunk_short, original + b"\x00\x00\x00\x10" + b"0" * 16, b"junk" + original):
        sealed.write_bytes(bad)
        with pytest.raises(crypto.CryptoError):
            crypto.decrypt_file(sealed, back, KEY)
    sealed.write_bytes(original)
    with pytest.raises(crypto.CryptoError):
        crypto.decrypt_file(sealed, back, KEY[::-1])
    with pytest.raises(crypto.CryptoError):
        crypto.encrypt_file(plain, sealed, "short")


def test_stored_file_is_not_readable_without_the_key(admin, store):
    backup = take(admin)
    assert backup.status == "verified", backup.error
    raw = store._p(backup.storage_key).read_bytes()
    assert raw.startswith(crypto.MAGIC) and b"Marker Company" not in raw and b"SQLite format" not in raw
    assert backup.size_bytes == len(raw) and backup.sha256 and backup.key_fingerprint == crypto.fingerprint(KEY)
    assert AuditLog.objects.filter(action="backup.verified").exists()


# ---------------------------------------------------------------- verification and failures
def test_not_configured_is_a_failure_never_a_fake_success(admin, outbox):
    backup = take(admin)
    assert backup.status == "failed" and "R2" in backup.error and not backup.verified_at
    assert outbox.to("root@p.test")[0]["subject"].startswith("A manual backup failed")


def test_corrupted_upload_is_detected(admin, store, outbox, monkeypatch):
    original = store.put

    def corrupt(path, key):
        original(path, key)
        with open(store._p(key), "ab") as f:
            f.write(b"x")

    monkeypatch.setattr(store, "put", corrupt)
    backup = take(admin)
    assert backup.status == "failed" and "does not match" in backup.error and outbox.messages


def test_reverify_catches_later_damage(admin, store):
    backup = take(admin)
    store._p(backup.storage_key).write_bytes(b"damaged")
    assert services.reverify(backup, user=admin).status == "failed"


def test_only_one_backup_runs_and_stale_runs_are_released(admin, store):
    first = services.start(kind="manual")
    with pytest.raises(adapters.BackupError):
        services.start(kind="manual")
    Backup.objects.filter(pk=first.pk).update(created_at=timezone.now() - timedelta(hours=7))
    services.start(kind="manual")
    first.refresh_from_db()
    assert first.status == "failed"


# ---------------------------------------------------------------- retention
def test_retention_removes_old_files_but_never_the_newest_good_one(admin, store, settings):
    settings.BACKUP_RETENTION_DAYS = 30
    old, newer = take(admin), take(admin)
    Backup.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=60))
    Backup.objects.filter(pk=newer.pk).update(created_at=timezone.now() - timedelta(days=45))
    assert services.apply_retention() == 1
    old.refresh_from_db()
    newer.refresh_from_db()
    assert old.status == "expired" and not old.storage_key and newer.status == "verified"
    assert len(list(store.root.iterdir())) == 1


# ---------------------------------------------------------------- restore
def test_restore_into_a_separate_database_recovers_the_data(admin, store, tmp_path):
    backup = take(admin)
    Tenant.objects.filter(slug="marker").delete()  # "disaster"
    target = tmp_path / "restored.sqlite3"
    record = services.restore(backup, target=str(target), user=admin)
    assert record.status == "succeeded", record.error
    db = sqlite3.connect(target)
    assert db.execute("SELECT name FROM tenants_tenant").fetchall() == [("Marker Company",)]
    db.close()
    assert record.safety_backup.kind == "pre_restore" and record.safety_backup.status == "verified"
    assert record.target_label == "restored.sqlite3"
    assert AuditLog.objects.filter(action="restore.succeeded").exists()


def test_restore_refuses_live_database_unverified_backups_and_missing_target(admin, store, tmp_path):
    from django.db import connection

    backup = take(admin)
    with pytest.raises(adapters.BackupError, match="live database"):
        services.restore(backup, target=str(connection.settings_dict["NAME"]))
    with pytest.raises(adapters.BackupError, match="No restore target"):
        services.restore(backup, target="")
    Backup.objects.filter(pk=backup.pk).update(status="failed")
    backup.refresh_from_db()
    with pytest.raises(adapters.BackupError, match="verified"):
        services.restore(backup, target=str(tmp_path / "t"))
    assert not Restore.objects.exists()


def test_postgres_same_database_detection_ignores_neon_pooler(settings):
    settings.DATABASE_URL_RAW = "postgresql://u:p@ep-abc-pooler.region.aws.neon.tech/main?sslmode=require"
    settings.DIRECT_DATABASE_URL = ""
    assert adapters.target_is_live("postgresql://u:other@ep-abc.region.aws.neon.tech/main", "postgresql")
    assert not adapters.target_is_live("postgresql://u:p@ep-restore.region.aws.neon.tech/main", "postgresql")


def test_postgres_tools_get_password_from_environment_not_command_line(settings, monkeypatch, tmp_path):
    settings.DIRECT_DATABASE_URL = "postgresql://owner:s3cr%40t@db.example.test:5433/rental"
    seen = {}

    def fake_run(command, env, **kw):
        seen.update(command=command, env=env)
        return type("Done", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(adapters.subprocess, "run", fake_run)
    monkeypatch.setattr(adapters, "engine", lambda: "postgresql")
    adapters.dump(tmp_path / "d")
    assert "--format=custom" in seen["command"] and "db.example.test" in seen["command"] and "5433" in seen["command"]
    assert seen["env"]["PGPASSWORD"] == "s3cr@t" and not any("s3cr" in part for part in seen["command"])


# ---------------------------------------------------------------- access control and API
def test_platform_admin_without_backup_grant_and_tenant_users_are_refused(admin, store):
    plain = User.objects.create_user("plain@p.test", PW, full_name="P", role=Role.PLATFORM_ADMIN)
    tenant_admin = User.objects.create_user("t@t.test", PW, full_name="T", role=Role.COMPANY_ADMIN,
                                            tenant=Tenant.objects.get(slug="marker"))
    for user in (plain, tenant_admin):
        assert api(user).get("/api/v1/backups/").status_code == 403
        assert api(user).post("/api/v1/backups/").status_code == 403
    assert APIClient().get("/api/v1/backups/").status_code == 401


def test_grant_is_a_server_command_only_for_platform_admins(admin):
    plain = User.objects.create_user("plain@p.test", PW, full_name="P", role=Role.PLATFORM_ADMIN)
    call_command("backup_access", "plain@p.test")
    plain.refresh_from_db()
    assert plain.can_manage_backups
    with pytest.raises(CommandError):
        call_command("backup_access", "nobody@p.test")
    call_command("backup_access", "plain@p.test", "--revoke")
    plain.refresh_from_db()
    assert not plain.can_manage_backups


def test_api_backup_download_and_restore_need_reauthentication(admin, store, settings, tmp_path):
    client = api(admin)
    r = client.post("/api/v1/backups/")
    assert r.status_code == 202 and r.data["status"] == "verified"
    bid = r.data["id"]
    listing = client.get("/api/v1/backups/").data
    assert listing["problems"] == [] and "storage_key" not in listing["backups"][0] and KEY not in str(listing)
    assert client.post(f"/api/v1/backups/{bid}/download/", {"password": "wrong"}, format="json").status_code == 400
    ok = client.post(f"/api/v1/backups/{bid}/download/", {"password": PW}, format="json")
    assert ok.data["url"].startswith("https://r2.test/") and ok.data["expires_in"] == 120
    settings.RESTORE_DATABASE_URL = str(tmp_path / "api-restore.sqlite3")
    url = f"/api/v1/backups/{bid}/restore/"
    assert client.post(url, {"password": PW, "confirmation": "restore"}, format="json").status_code == 400
    assert client.post(url, {"password": "no", "confirmation": f"RESTORE {bid[:8]}"}, format="json").status_code == 400
    assert not Restore.objects.exists()
    done = client.post(url, {"password": PW, "confirmation": f"RESTORE {bid[:8]}"}, format="json")
    assert done.status_code == 201 and done.data["status"] == "succeeded"
    assert AuditLog.objects.filter(action="backup.reauthentication_failed").exists()


def test_restore_command_requires_exact_confirmation(admin, store, settings, tmp_path):
    backup = take(admin)
    settings.RESTORE_DATABASE_URL = str(tmp_path / "cli.sqlite3")
    with pytest.raises(CommandError, match="Confirmation"):
        call_command("restore_backup", str(backup.pk), "--confirm", "yes")
    call_command("restore_backup", str(backup.pk), "--confirm", f"RESTORE {str(backup.pk)[:8]}")
    assert Path(settings.RESTORE_DATABASE_URL).exists()


def test_scheduled_run_prunes_only_after_success(admin, store, monkeypatch):
    assert services.scheduled_run() == "verified"
    pruned = []
    monkeypatch.setattr(services, "apply_retention", lambda: pruned.append(1))
    monkeypatch.setattr(adapters, "dump", lambda path: (_ for _ in ()).throw(adapters.BackupError("disk full")))
    assert services.scheduled_run() == "failed" and pruned == []
