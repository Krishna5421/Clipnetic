"""Production settings for Vercel + Supabase.

Every required secret is validated at startup. If a required value is missing
the application refuses to start instead of running with unsafe defaults.
"""
from __future__ import annotations

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import (
    SUPABASE_SERVICE_ROLE_KEY,
    SUPABASE_URL,
    database_config_from_url,
    env_int,
    env_list,
)


def required(name: str) -> str:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        raise ImproperlyConfigured(f"Missing required production environment variable: {name}")
    return value.strip()


DEBUG = False

SECRET_KEY = required("DJANGO_SECRET_KEY")
if len(SECRET_KEY) < 40:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must contain at least 40 characters.")

_hmac_key = required("CLIPNETIC_HMAC_KEY")
if len(_hmac_key) < 32:
    raise ImproperlyConfigured("CLIPNETIC_HMAC_KEY must contain at least 32 characters.")
CLIPNETIC_HMAC_KEY = _hmac_key

# --- Database: Supabase PostgreSQL only, fail closed if missing ------------
DATABASE_URL = required("DATABASE_URL")
DATABASES = {"default": database_config_from_url(DATABASE_URL)}

# --- Hosts ----------------------------------------------------------------
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Missing required production environment variable: DJANGO_ALLOWED_HOSTS")
_vercel_url = (os.environ.get("VERCEL_URL") or "").strip()
if _vercel_url and _vercel_url not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_vercel_url)

CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
if _vercel_url:
    _origin = f"https://{_vercel_url}"
    if _origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_origin)
if not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured(
        "Missing required production environment variable: DJANGO_CSRF_TRUSTED_ORIGINS"
    )

# --- Supabase Storage -----------------------------------------------------
SUPABASE_URL = required("SUPABASE_URL").rstrip("/")
if not SUPABASE_URL.startswith("https://"):
    raise ImproperlyConfigured("SUPABASE_URL must use HTTPS.")
SUPABASE_SERVICE_ROLE_KEY = required("SUPABASE_SERVICE_ROLE_KEY")
SUPABASE_ORIGIN = f"https://{SUPABASE_URL.split('://', 1)[1].split('/', 1)[0]}"

# --- Google OAuth ---------------------------------------------------------
GOOGLE_CLIENT_ID = required("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = required("GOOGLE_CLIENT_SECRET")
SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
    "client_id": GOOGLE_CLIENT_ID,
    "secret": GOOGLE_CLIENT_SECRET,
    "key": "",
}

# --- Cleanup cron ---------------------------------------------------------
CRON_SECRET = required("CRON_SECRET")

# --- HTTPS, cookies and headers -------------------------------------------
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"

ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https"

# Keep logs on stdout for Vercel log collection.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "clipnetic": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
