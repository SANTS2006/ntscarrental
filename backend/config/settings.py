"""Django settings. All secrets and environment-specific values come from env vars."""
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, []),
    CORS_ALLOWED_ORIGINS=(list, []),
    REDIS_URL=(str, ""),
    TEMP_PASSWORD_TTL_HOURS=(int, 48),
    DB_CONN_MAX_AGE=(int, 0),  # the app runs under ASGI, where kept-open connections pile up
)
environ.Env.read_env(BASE_DIR / ".env")

# Render sets RENDER and RENDER_EXTERNAL_HOSTNAME on its services.
ON_RENDER = env.bool("RENDER", default=False)
SITE_URL = "https://ntscarrental.onrender.com"

DEBUG = env("DJANGO_DEBUG")
SECRET_KEY = env("DJANGO_SECRET_KEY", default="insecure-dev-key" if DEBUG else None)
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")

# The public address. Every link in an email is built from it. Hosted, it can never be a localhost address.
FRONTEND_BASE_URL = env("FRONTEND_BASE_URL", default="").rstrip("/")
if ON_RENDER and (not FRONTEND_BASE_URL or "localhost" in FRONTEND_BASE_URL or "127.0.0.1" in FRONTEND_BASE_URL):
    FRONTEND_BASE_URL = SITE_URL
FRONTEND_BASE_URL = FRONTEND_BASE_URL or "http://localhost:5173"
if ON_RENDER:
    for host in (urlsplit(FRONTEND_BASE_URL).hostname, env("RENDER_EXTERNAL_HOSTNAME", default="")):
        if host and host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(host)

INSTALLED_APPS = [
    "daphne",  # first, so `runserver` also serves WebSockets
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "apps.core",
    "apps.tenants",
    "apps.accounts",
    "apps.branches",
    "apps.staff",
    "apps.fleet",
    "apps.customers",
    "apps.reservations",
    "apps.payments",
    "apps.billing",
    "apps.feedback",
    "apps.monitoring",
    "apps.rentals",
    "apps.maintenance",
    "apps.reports",
    "apps.payroll",
    "apps.offerings",
    "apps.notifications",
    "apps.backups",
    "apps.audit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "apps.monitoring.capture.MetricsMiddleware",
    "apps.core.middleware.RequestSizeLimitMiddleware",
    "apps.core.middleware.SameOriginMiddleware",
    "apps.core.middleware.PlatformGateMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.MaintenanceMiddleware",
    "apps.core.middleware.TenantContextMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# --- Exposure ---
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=0)  # reverse proxies in front of Django
ENABLE_DJANGO_ADMIN = env.bool("ENABLE_DJANGO_ADMIN", default=False)
ENABLE_API_DOCS = env.bool("ENABLE_API_DOCS", default=DEBUG)
MAX_REQUEST_BYTES = env.int("MAX_REQUEST_BYTES", default=12 * 1024 * 1024)

# --- Database: Neon PostgreSQL via DATABASE_URL (SQLite only as a local fallback) ---
DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}
DATABASES["default"]["CONN_MAX_AGE"] = env("DB_CONN_MAX_AGE")
DATABASES["default"]["ATOMIC_REQUESTS"] = False
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True  # Neon closes idle connections
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    # Neon requires TLS; pooled (PgBouncer) endpoints need server-side cursors off.
    DATABASES["default"].setdefault("OPTIONS", {}).setdefault("sslmode", "require")
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True

# --- Backups: Cloudflare R2 (secrets from env only) ---
DATABASE_URL_RAW = env("DATABASE_URL", default="")
DIRECT_DATABASE_URL = env("DIRECT_DATABASE_URL", default="")
RESTORE_DATABASE_URL = env("RESTORE_DATABASE_URL", default="")
R2_ACCOUNT_ID = env("R2_ACCOUNT_ID", default="")
R2_ACCESS_KEY_ID = env("R2_ACCESS_KEY_ID", default="")
R2_SECRET_ACCESS_KEY = env("R2_SECRET_ACCESS_KEY", default="")
R2_BUCKET = env("R2_BUCKET", default="")
BACKUP_ENCRYPTION_KEY = env("BACKUP_ENCRYPTION_KEY", default="")
BACKUP_RETENTION_DAYS = env.int("BACKUP_RETENTION_DAYS", default=30)
BACKUP_INTERVAL_HOURS = env.int("BACKUP_INTERVAL_HOURS", default=24)
PG_DUMP_PATH = env("PG_DUMP_PATH", default="pg_dump")
PG_RESTORE_PATH = env("PG_RESTORE_PATH", default="pg_restore")

# --- Cache / Redis ---
REDIS_URL = env("REDIS_URL")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- Channels (live notifications). Without Redis the layer is in-memory: ONE server process only. ---
if REDIS_URL:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}}
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# Free hosting has no Redis. Keeping the cache in the database makes rate limits, sign-in lockouts and
# "already sent" markers survive restarts. Needs `manage.py createcachetable` (the build script runs it).
if not REDIS_URL and env.bool("CACHE_IN_DATABASE", default=ON_RENDER):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "django_cache",
                          "OPTIONS": {"MAX_ENTRIES": 10000}}}

# --- Celery ---
# Without a separate worker, tasks run inside the web process and the scheduled ones from a timer in it.
RUN_SCHEDULER = env.bool("RUN_SCHEDULER", default=ON_RENDER)
CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_RESULT_BACKEND = REDIS_URL or "cache+memory://"
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=ON_RENDER or not REDIS_URL)
CELERY_TASK_ACKS_LATE = True
CELERY_BEAT_SCHEDULE = {
    "expire-unpaid-reservations": {"task": "apps.reservations.tasks.expire_unpaid_reservations", "schedule": 60.0},
}
CELERY_BEAT_SCHEDULE["reconcile-pending-payments"] = {"task": "apps.payments.tasks.reconcile_pending_payments",
                                                      "schedule": 300.0}
CELERY_BEAT_SCHEDULE["reconcile-subscription-payments"] = {
    "task": "apps.billing.tasks.reconcile_subscription_payments", "schedule": 300.0}
CELERY_BEAT_SCHEDULE["subscription-renewals"] = {
    "task": "apps.billing.tasks.send_subscription_renewals", "schedule": 86400.0}
CELERY_BEAT_SCHEDULE["suspend-unpaid-companies"] = {
    "task": "apps.billing.tasks.suspend_unpaid_companies", "schedule": 3600.0}
# --- Monime (secrets from env only). MONIME_AMOUNT_UNIT must be set to "minor" or "major" after confirming with Monime ---
MONIME_ACCESS_TOKEN = env("MONIME_ACCESS_TOKEN", default="")
MONIME_SPACE_ID = env("MONIME_SPACE_ID", default="")
MONIME_WEBHOOK_SECRET = env("MONIME_WEBHOOK_SECRET", default="")
MONIME_VERSION = env("MONIME_VERSION", default="caph.2025-08-23")
MONIME_BASE_URL = env("MONIME_BASE_URL", default="https://api.monime.io")
MONIME_AMOUNT_UNIT = env("MONIME_AMOUNT_UNIT", default="")
REQUIRE_CASHIER_SHIFT = env.bool("REQUIRE_CASHIER_SHIFT", default=True)
PAYMENT_GRACE_MINUTES = env.int("PAYMENT_GRACE_MINUTES", default=30)
CELERY_BEAT_SCHEDULE["fleet-reminders"] = {"task": "apps.maintenance.tasks.send_fleet_reminders", "schedule": 86400.0}
CELERY_BEAT_SCHEDULE["reservation-reminders"] = {"task": "apps.notifications.tasks.send_reservation_reminders",
                                                 "schedule": 3600.0}
CELERY_BEAT_SCHEDULE["expired-tokens"] = {"task": "apps.accounts.tasks.flush_expired_tokens", "schedule": 86400.0}
CELERY_BEAT_SCHEDULE["scheduled-reports"] = {"task": "apps.reports.tasks.send_scheduled_reports", "schedule": 3600.0}
CELERY_BEAT_SCHEDULE["database-backup"] = {"task": "apps.backups.tasks.scheduled_backup",
                                          "schedule": BACKUP_INTERVAL_HOURS * 3600.0}
CELERY_BEAT_SCHEDULE["prune-monitoring"] = {"task": "apps.monitoring.tasks.prune_monitoring", "schedule": 86400.0}
MAX_OPEN_HOLDS_PER_CUSTOMER = env.int("MAX_OPEN_HOLDS_PER_CUSTOMER", default=3)

# --- Auth ---
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.PlatformBackend"]
SILENCED_SYSTEM_CHECKS = ["auth.W004"]  # the email is unique per company, not across the whole platform
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
TEMP_PASSWORD_TTL_HOURS = env("TEMP_PASSWORD_TTL_HOURS")

# --- Email verification codes ---
VERIFICATION_CODE_TTL_MINUTES = env.int("VERIFICATION_CODE_TTL_MINUTES", default=15)
VERIFICATION_MAX_ATTEMPTS = env.int("VERIFICATION_MAX_ATTEMPTS", default=5)
VERIFICATION_RESEND_COOLDOWN_SECONDS = env.int("VERIFICATION_RESEND_COOLDOWN_SECONDS", default=60)
LOGIN_LOCKOUT_ATTEMPTS = env.int("LOGIN_LOCKOUT_ATTEMPTS", default=5)
LOGIN_LOCKOUT_MINUTES = env.int("LOGIN_LOCKOUT_MINUTES", default=15)
TERMS_VERSION = env("TERMS_VERSION", default="1")

# --- Integrations (secrets from env only) ---
BREVO_API_KEY = env("BREVO_API_KEY", default="")
BREVO_SENDER_EMAIL = env("BREVO_SENDER_EMAIL", default="no-reply@example.com")
GOOGLE_OAUTH_CLIENT_ID = env("GOOGLE_OAUTH_CLIENT_ID", default="")
PLATFORM_NAME = env("PLATFORM_NAME", default="NTS Car Rental System")
PLATFORM_BRAND_COLOR = env("PLATFORM_BRAND_COLOR", default="#1D4ED8")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.core.authentication.TenantAwareJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "apps.core.permissions.PasswordChangeNotRequired",
        "apps.core.permissions.CustomerEmailVerified",
    ],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle", "rest_framework.throttling.UserRateThrottle"],
    "NUM_PROXIES": TRUSTED_PROXY_COUNT,  # otherwise a forged X-Forwarded-For would dodge every limit
    "DEFAULT_THROTTLE_RATES": {"admin_write": "120/hour", "webhook": "600/min", "anon": "60/min", "user": "300/min", "login": "10/min", "gate": env("PLATFORM_GATE_RATE", default="6/hour"), "session": "120/min", "enquiry": "10/hour", "sensitive": "10/hour",
                               "register": "10/hour", "booking": "20/hour", "payment": "20/hour", "quote": "60/hour", "verify": "10/min", "resend": "5/hour", "reset": "5/hour", "avatar": "20/hour", "two_factor": "20/hour", "contact": "10/hour", "feedback": "10/hour"},
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
}
SPECTACULAR_SETTINGS = {"TITLE": "NTS Car Rental System API", "VERSION": "1.0.0", "SERVE_INCLUDE_SCHEMA": False}

# --- Cross-origin and cross-site protection ---
# The website and the API are served from one address, so no other origin is ever allowed to call the API.
CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS")
if ON_RENDER:
    CORS_ALLOWED_ORIGINS = [FRONTEND_BASE_URL]
CORS_URLS_REGEX = r"^/api/.*$"
CSRF_TRUSTED_ORIGINS = list(CORS_ALLOWED_ORIGINS)
SESSION_COOKIE_SAMESITE = "Strict"
CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_HTTPONLY = True
# The platform console's secret address prefix (see apps/accounts/gate.py).
PLATFORM_GATE_REQUIRED = env.bool("PLATFORM_GATE_REQUIRED", default=True)
PLATFORM_GATE_MINUTES = env.int("PLATFORM_GATE_MINUTES", default=240)
PLATFORM_GATE_MAX_OPEN = env.int("PLATFORM_GATE_MAX_OPEN", default=20)
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
# Google's sign-in window must be able to answer the page that opened it.
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin-allow-popups" if GOOGLE_OAUTH_CLIENT_ID else "same-origin"
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/"]  # monitors on the server itself use plain HTTP
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# --- i18n / static ---
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The built website (`npm run build`). When present, Django serves it, so one service hosts everything.
FRONTEND_DIST = Path(env("FRONTEND_DIST", default=str(BASE_DIR.parent / "frontend" / "dist")))
if FRONTEND_DIST.is_dir():
    WHITENOISE_ROOT = FRONTEND_DIST
    # Built file names contain a hash of their contents, so they can be cached for good.
    WHITENOISE_IMMUTABLE_FILE_TEST = r"^/assets/"
    WHITENOISE_MIMETYPES = {".webmanifest": "application/manifest+json"}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Logging (never log secrets/passwords) ---
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"},
                 "errors": {"class": "apps.monitoring.capture.ErrorRecorder", "level": "ERROR"}},
    "root": {"handlers": ["console", "errors"], "level": env("LOG_LEVEL", default="INFO")},
}

# --- File storage: Cloudinary (images, documents). Backups use Cloudflare R2 (added with the backup module). ---
CLOUDINARY_CLOUD_NAME = env("CLOUDINARY_CLOUD_NAME", default="")
CLOUDINARY_API_KEY = env("CLOUDINARY_API_KEY", default="")
CLOUDINARY_API_SECRET = env("CLOUDINARY_API_SECRET", default="")
UPLOAD_MAX_IMAGE_BYTES = env.int("UPLOAD_MAX_IMAGE_BYTES", default=5 * 1024 * 1024)
