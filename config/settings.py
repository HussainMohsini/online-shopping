"""
Django settings for the online shopping project.

All deployment-specific values and secrets come from environment variables.
For local development, copy ``.env.example`` to ``.env``; it is loaded below
(real environment variables always win over the file).
"""

import os
import sys
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path):
    """Minimal .env loader (KEY=VALUE lines). Existing env vars are kept."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


_load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


# --- Core -------------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        # Development-only key. Never used when DEBUG is off.
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is not enabled. "
            "For local development copy .env.example to .env."
        )

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]" if DEBUG else "")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Project apps
    "core",
    "accounts.apps.AccountsConfig",
    "products.apps.ProductsConfig",
    "cart",
    "orders",
    "payments",
    "dashboard.apps.DashboardConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database ---------------------------------------------------------------
# SQLite by default. Set DATABASE_ENGINE=mysql for MySQL 8.0.11+ / MariaDB 10.5+
# (requires `pip install -r requirements-mysql.txt`) or DATABASE_ENGINE=postgresql
# for PostgreSQL (requires `pip install -r requirements-postgres.txt`).

DATABASE_ENGINE = os.environ.get("DATABASE_ENGINE", "sqlite").lower()

if DATABASE_ENGINE == "mysql":
    if not os.environ.get("MYSQL_PASSWORD") and not DEBUG:
        raise ImproperlyConfigured("MYSQL_PASSWORD must be set when DJANGO_DEBUG is not enabled.")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": os.environ.get("MYSQL_DATABASE", "shop"),
            "USER": os.environ.get("MYSQL_USER", "shop"),
            "PASSWORD": os.environ.get("MYSQL_PASSWORD", ""),
            "HOST": os.environ.get("MYSQL_HOST", "127.0.0.1"),
            "PORT": os.environ.get("MYSQL_PORT", "3306"),
            "CONN_MAX_AGE": 60,
            "OPTIONS": {
                "charset": "utf8mb4",
                # Fail fast (seconds) when a remote database is unreachable.
                "connect_timeout": int(os.environ.get("MYSQL_CONNECT_TIMEOUT", 10)),
                # sql_mode is left at the server default (strict on MySQL 8 and
                # MariaDB); Django's check mysql.W002 warns if it is not.
                **(
                    {"ssl": {"ca": os.environ["MYSQL_SSL_CA"]}}
                    if os.environ.get("MYSQL_SSL_CA")
                    else {}
                ),
            },
            "TEST": {"CHARSET": "utf8mb4"},
        }
    }
elif DATABASE_ENGINE in {"postgres", "postgresql"}:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "shop"),
            "USER": os.environ.get("POSTGRES_USER", "shop"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / os.environ.get("SQLITE_NAME", "db.sqlite3"),
            "OPTIONS": {
                # BEGIN IMMEDIATE: writers queue instead of failing with
                # "database is locked" on read-then-write upgrades.
                "transaction_mode": "IMMEDIATE",
                "timeout": 20,
            },
            # File-backed so the multi-threaded concurrency tests share one
            # database (in-memory SQLite uses table-level shared-cache locks).
            "TEST": {"NAME": BASE_DIR / "test_db.sqlite3"},
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

TEST_RUNNER = "core.test_runner.ShopTestRunner"

# --- Auth -------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "products:home"
LOGOUT_REDIRECT_URL = "products:home"

# Password-reset emails go to the console in DEBUG; set EMAIL_* in production.
EMAIL_BACKEND = os.environ.get(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend"
    if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend",
)
DEFAULT_FROM_EMAIL = os.environ.get("DJANGO_DEFAULT_FROM_EMAIL", "noreply@localhost")
EMAIL_HOST = os.environ.get("DJANGO_EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("DJANGO_EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("DJANGO_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("DJANGO_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("DJANGO_EMAIL_USE_TLS", False)

# --- i18n -------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

# --- Static and media files -------------------------------------------------

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Uploaded product images: hard cap on request bodies kept in memory.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
PRODUCT_IMAGE_MAX_BYTES = 2 * 1024 * 1024

# --- Security ---------------------------------------------------------------

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = int(os.environ.get("DJANGO_SESSION_AGE", 60 * 60 * 24 * 14))
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", 60 * 60 * 24 * 365))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", True)
    SECURE_HSTS_PRELOAD = env_bool("DJANGO_HSTS_PRELOAD", False)
    if env_bool("DJANGO_BEHIND_PROXY", False):
        # Only enable when a trusted reverse proxy sets/strips this header.
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# --- Shop settings ----------------------------------------------------------

# Prices are stored as plain decimals and shown as "1,250 AFN" (Afghani).
CURRENCY_CODE = os.environ.get("SHOP_CURRENCY_CODE", "AFN")
# Sent by `manage.py fetch_product_photos` (Wikimedia requires real contact details).
WIKIMEDIA_USER_AGENT = os.environ.get(
    "WIKIMEDIA_USER_AGENT",
    "BaharSahrabShop/1.0 (demo shop catalogue; set WIKIMEDIA_USER_AGENT with your contact email)",
)
SHOP_NAME = os.environ.get("SHOP_NAME", "Bahar Sahrab Online Shopping")

# Simulated payments: NO real money moves. Enabled by default only in DEBUG.
# A production deployment needs a real gateway integration (see README).
PAYMENT_SIMULATION_ENABLED = env_bool("PAYMENT_SIMULATION_ENABLED", DEBUG)

# Unpaid orders older than this are cancelled by `manage.py cancel_expired_orders`.
UNPAID_ORDER_TTL_HOURS = int(os.environ.get("UNPAID_ORDER_TTL_HOURS", 48))

LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", 5))
PRODUCTS_PER_PAGE = 12
DASHBOARD_PER_PAGE = 20

# Default storefront catalogue: created on migrate (idempotent; never overwrites
# existing SKUs). Disabled automatically during `manage.py test`.
SEED_DEFAULT_PRODUCT_COUNT = int(os.environ.get("SEED_DEFAULT_PRODUCT_COUNT", 100))
SEED_DEFAULT_PRODUCTS_ON_MIGRATE = env_bool("SEED_DEFAULT_PRODUCTS_ON_MIGRATE", True)
if len(sys.argv) >= 2 and sys.argv[1] == "test":
    SEED_DEFAULT_PRODUCTS_ON_MIGRATE = False

# --- Logging ----------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        # Quiet the per-request noise, keep errors.
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
    },
}

TWOPLACES = Decimal("0.01")
