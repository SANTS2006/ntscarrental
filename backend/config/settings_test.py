"""Test settings: isolated from .env so automated tests can never touch live services
(Neon, Redis, Brevo, Google, payment gateways) or send real email."""
from .settings import *  # noqa: F401,F403

SECRET_KEY = "test-only-secret-key-never-use-in-production"
DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
import os

import dj_database_url

# Default: in-memory SQLite. Set TEST_DATABASE_URL to a THROWAWAY PostgreSQL server to also run the
# PostgreSQL-only tests (exclusion constraint, real concurrency). Never point it at production data.
_pg = os.environ.get("TEST_DATABASE_URL")
DATABASES = {"default": dj_database_url.parse(_pg) if _pg else {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
REDIS_URL = ""
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
CELERY_TASK_ALWAYS_EAGER = True
BREVO_API_KEY = ""
GOOGLE_OAUTH_CLIENT_ID = ""
SECURE_SSL_REDIRECT = False
FRONTEND_BASE_URL = "http://localhost:5173"
CLOUDINARY_CLOUD_NAME = CLOUDINARY_API_KEY = CLOUDINARY_API_SECRET = ""  # tests stub storage
REQUIRE_CASHIER_SHIFT = False  # tests that cover shift enforcement turn it on explicitly
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
DATABASE_URL_RAW = DIRECT_DATABASE_URL = RESTORE_DATABASE_URL = ""
R2_ACCOUNT_ID = R2_ACCESS_KEY_ID = R2_SECRET_ACCESS_KEY = R2_BUCKET = BACKUP_ENCRYPTION_KEY = ""

# Tests never serve the built website from disk.
WHITENOISE_ROOT = None
