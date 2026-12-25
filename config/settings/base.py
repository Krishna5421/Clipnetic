"""Base settings shared by every Clipnetic environment.

Only non-secret defaults live here. Secrets are read from environment variables.
Production requirements are enforced in production.py so the app fails safely
instead of silently falling back to an insecure configuration.
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        raw = default
    return [item.strip() for item in raw.split(",") if item.strip()]


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f"Environment variable {name} must be an integer.") from exc


def origin_from_url(url: str | None) -> str:
    """Return scheme://host[:port] for a URL, or an empty string."""
    if not url:
        return ""
    candidate = url if "://" in url else f"https://{url}"
    parsed = urlparse(candidate)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def database_config_from_url(url: str) -> dict:
    """Build a Django PostgreSQL config from a Supabase connection URI.

    Works with the direct connection URI and with the transaction pooler URI
    (port 6543). Pooler connections use no server-side cursors. SSL defaults
    to "require" because Supabase rejects connections without TLS.

    Connections are reused for a bounded time (DATABASE_CONN_MAX_AGE, default
    300 seconds) and checked before reuse. A warm serverless instance skips a
    new TLS connection on each request, while a stale or frozen socket is
    closed and reopened instead of being reused unsafely. Set
    DATABASE_CONN_MAX_AGE=0 to open a fresh connection per request.
    """
    raw = (url or "").strip().strip("\"'").strip()
    if not raw:
        raise ImproperlyConfigured("DATABASE_URL is empty.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL connection string.")
    if not parsed.hostname or not parsed.path.lstrip("/"):
        raise ImproperlyConfigured("DATABASE_URL is missing a host or database name.")
    try:
        port = parsed.port or 5432
    except ValueError as exc:
        raise ImproperlyConfigured("DATABASE_URL has an invalid port.") from exc

    query = {key.lower(): values for key, values in parse_qs(parsed.query).items()}
    sslmode = (query.get("sslmode") or ["require"])[0] or "require"
    pooler_mode = (query.get("pgbouncer") or query.get("pool_mode") or [""])[0].lower()
    host = parsed.hostname or ""
    is_pooler = port == 6543 or pooler_mode in {"true", "1"} or "pooler.supabase.com" in host

    options = {
        "sslmode": sslmode,
        "connect_timeout": env_int("DATABASE_CONNECT_TIMEOUT", 10),
        "application_name": env("DATABASE_APPLICATION_NAME", "clipnetic") or "clipnetic",
    }
    conn_max_age = max(0, env_int("DATABASE_CONN_MAX_AGE", 300))
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": host,
        "PORT": str(port),
        # Bounded reuse per warm serverless instance; stale sockets are checked.
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": bool(conn_max_age),
        "DISABLE_SERVER_SIDE_CURSORS": bool(is_pooler),
        "OPTIONS": options,
    }


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "rest_framework",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "apps.core",
    "apps.accounts",
    "apps.shares",
    "apps.storage",
    "apps.api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Database: configured per environment. Production always requires PostgreSQL.
# ---------------------------------------------------------------------------
DATABASES: dict = {}

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

SITE_ID = 1

LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "/share/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

# Google Sign-In only. No email/password registration and no SMTP is configured.
SOCIALACCOUNT_ONLY = True
SOCIALACCOUNT_EMAIL_VERIFICATION = "none"
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_ADAPTER = "apps.accounts.adapters.ClipneticSocialAccountAdapter"
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*"]
ACCOUNT_LOGOUT_ON_GET = False
ACCOUNT_SESSION_REMEMBER = True
ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https"

GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET")

SOCIALACCOUNT_PROVIDERS: dict = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "OAUTH_PKCE_ENABLED": True,
    }
}
if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
    SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
        "client_id": GOOGLE_CLIENT_ID,
        "secret": GOOGLE_CLIENT_SECRET,
        "key": "",
    }

# ---------------------------------------------------------------------------
# Sessions and CSRF
# ---------------------------------------------------------------------------
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7  # 7 days
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # the frontend reads the cookie value for the X-CSRFToken header
CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"

# JSON bodies carry text/code items of up to 1 MB (plus JSON escaping overhead).
# File bytes never pass through Django: the browser uploads directly to Supabase.
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# REST framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
    ],
    "EXCEPTION_HANDLER": "apps.api.exceptions.api_exception_handler",
    "UNAUTHENTICATED_USER": None,
    "COERCE_DECIMAL_TO_STRING": False,
}

# ---------------------------------------------------------------------------
# Supabase (server-side only). Values come from the environment.
# ---------------------------------------------------------------------------
SUPABASE_URL = (env("SUPABASE_URL") or "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = env("SUPABASE_SERVICE_ROLE_KEY") or ""
# New Supabase secret keys ("sb_secret_...") are opaque strings, not JWTs.
# Legacy service_role keys are JWTs ("eyJ..."). The storage client sends each
# kind on the header that Supabase accepts (see apps/storage/client.py).
SUPABASE_KEY_IS_OPAQUE_SECRET = SUPABASE_SERVICE_ROLE_KEY.startswith("sb_")
SUPABASE_STORAGE_BUCKET = env("SUPABASE_STORAGE_BUCKET", "clipnetic-shares") or "clipnetic-shares"
SUPABASE_ORIGIN = origin_from_url(SUPABASE_URL)

# ---------------------------------------------------------------------------
# Clipnetic application settings
# ---------------------------------------------------------------------------
CLIPNETIC_HMAC_KEY = env("CLIPNETIC_HMAC_KEY")
CRON_SECRET = env("CRON_SECRET")
RETRIEVAL_TOKEN_MAX_AGE = 6 * 60 * 60  # seconds
UPLOAD_SESSION_TTL = 30 * 60  # seconds
DRAFT_SHARE_TTL = 60 * 60  # seconds
RATE_LIMIT_WINDOW = 10 * 60  # seconds
RATE_LIMIT_MAX_FAILURES = 10
RATE_LIMIT_LOCK_SECONDS = 15 * 60
CLEANUP_BATCH_SIZE = 50
